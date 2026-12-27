"""Append-only public event projection. Do not publish model prompts or secrets."""

import bisect
import collections
import datetime
import hashlib
import json
import re
import time
from .plugins import dump, load

SENSITIVE = re.compile(
    r"(password|api.?key|secret|token|credential|auth|session_cookie|chat|prompt|private|hand|bearer|^cards?$)",
    re.I,
)


def clean(value):
    if isinstance(value, dict):
        return {
            k: (
                "[redacted]"
                if SENSITIVE.search(k)
                and not (k in ("input_tokens", "output_tokens") and type(v) is int)
                else clean(v)
            )
            for k, v in value.items()
        }
    if isinstance(value, (tuple, list)):
        return list(map(clean, value))
    if isinstance(value, str):
        return re.sub(r"(?i)(bearer\s+|sk-)[^\s]+", r"\1[redacted]", value[:4096])
    return value


class Trace:
    def __init__(self, path, lock):
        self.path = path
        path.mkdir(parents=True, exist_ok=False)
        dump(path / "manifest.lock.json", clean(lock))
        self.file = (path / "events.jsonl").open("w", encoding="utf-8")
        self.recent = collections.deque(maxlen=150)
        self.n = 0
        self.start = time.perf_counter()
        self.counts = collections.Counter()

    def lock_runtime(self, seats):
        path = self.path / "manifest.lock.json"
        data = load(path)
        data["initial_handshake"] = clean(seats)
        dump(path, data)

    def emit(self, seat, kind, **fields):
        if self.file.closed:
            return
        self.n += 1
        self.counts[kind] += 1
        record = {
            "seq": self.n,
            "at": datetime.datetime.now().strftime("%H:%M:%S"),
            "ms": round((time.perf_counter() - self.start) * 1000),
            "seat": seat,
            "type": kind,
        }
        for k in ("source", "action", "status", "reason"):
            record[k] = fields.pop(k, "")
        record["detail"] = fields
        record = clean(record)
        self.file.write(
            json.dumps(
                record, ensure_ascii=False, allow_nan=False, separators=(",", ":")
            )
            + "\n"
        )
        if kind != "observation" or self.n % 20 == 0:
            self.file.flush()
        if kind not in ("observation", "window", "decision_request"):
            self.recent.append(record)

    def finish(self, snapshot):
        if self.file.closed:
            return
        self.file.close()
        with (self.path / "events.jsonl").open("rb") as f:
            digest = hashlib.file_digest(f, "sha256").hexdigest()
        dump(
            self.path / "summary.json",
            {
                **snapshot,
                "running": False,
                "recording": False,
                "counts": dict(self.counts),
                "duration_ms": round(1000 * (time.perf_counter() - self.start)),
                "sha256": digest,
            },
        )


class Replay:
    def __init__(self, path):
        self.path = path
        self.data = load(path / "summary.json")
        with (path / "events.jsonl").open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != self.data["sha256"]:
                raise ValueError("events.jsonl checksum mismatch")
        self.data.update(replay=True, running=False, recording=False)
        self.duration = self.data["duration_ms"]
        self.ms = self.duration
        self.started = None
        self.index = {}
        self.events = []
        with (path / "events.jsonl").open("rb") as f:
            while True:
                offset = f.tell()
                line = f.readline()
                if not line:
                    break
                e = json.loads(line)
                if e["type"] == "observation":
                    self.index.setdefault(e["seat"], []).append((e["ms"], offset))
                elif e["type"] not in ("decision_request", "window"):
                    self.events.append(e)
        self.event_times = [e["ms"] for e in self.events]

    def _time(self):
        at = (
            self.ms
            if self.started is None
            else self.ms + int((time.perf_counter() - self.started) * 1000)
        )
        if at >= self.duration:
            self.ms = self.duration
            self.started = None
            return self.duration
        return at

    def playback(self, ms=None, playing=None):
        if (
            ms is not None
            and type(ms) is not int
            or playing is not None
            and type(playing) is not bool
        ):
            raise ValueError("expected integer ms and boolean playing")
        self.ms = self._time() if ms is None else min(max(ms, 0), self.duration)
        on = self.started is not None if playing is None else playing
        self.started = time.perf_counter() if on else None

    def state(self):
        at = self._time()
        end = bisect.bisect_right(self.event_times, at)
        frame = {
            **self.data,
            "ms": at,
            "playing": self.started is not None,
            "events": self.events[max(0, end - 150) : end],
        }
        if at == self.duration:
            return frame
        frame["seats"] = []
        with (self.path / "events.jsonl").open("rb") as f:
            for old in self.data["seats"]:
                seat = dict(
                    old,
                    view={},
                    tick=None,
                    obs_age_ms=None,
                    score=None,
                    error="",
                    active=None,
                    active_source="",
                    status="EXTERNAL" if old["status"] == "EXTERNAL" else "IDLE",
                )
                pairs = self.index.get(seat["id"], [])
                i = bisect.bisect_right(pairs, (at, float("inf"))) - 1
                if i >= 0:
                    ts, offset = pairs[i]
                    f.seek(offset)
                    e = json.loads(f.readline())["detail"]
                    seat.update(
                        view=e["view"],
                        tick=e.get("tick"),
                        control_rev=e["control_rev"],
                        obs_age_ms=at - ts,
                    )
                for j in range(end - 1, -1, -1):
                    e = self.events[j]
                    if e["seat"] != seat["id"]:
                        continue
                    if e["type"] == "command":
                        seat.update(
                            active=e["action"],
                            active_source=e["source"],
                            status="ACTIVE",
                        )
                        break
                    if e["type"] == "control" and e["action"] == "stop":
                        seat.update(status="STOPPED")
                        break
                    if e["type"] in (
                        "result",
                        "disconnect",
                        "ended",
                        "released",
                        "error",
                    ):
                        seat.update(
                            status="ENDED"
                            if e["type"] in ("disconnect", "ended")
                            else "WAITING",
                            score=e["detail"].get("score"),
                        )
                        break
                frame["seats"].append(seat)
        return frame
