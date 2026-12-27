"""Public plug-in SDK. stdio is for the wire. Diagnostics belong on stderr."""

import asyncio
import inspect
import json
import sys
import time
from collections import OrderedDict
from .plugins import Plugin, check_schema, loads


def write(m):
    print(
        json.dumps(m, ensure_ascii=False, allow_nan=False, separators=(",", ":")),
        flush=True,
    )


def receive():
    raw = sys.stdin.readline()
    return loads(raw) if raw else {"type": "close"}


async def maybe(value):
    return await value if inspect.isawaitable(value) else value


class Context:
    """One point-in-time, private decision request."""

    def __init__(self, request, init):
        self.request = request
        self.config = init.get("config", {})
        self.seat = init.get("seat", {})
        self.actions = init.get("actions", {})
        self.view = request["view"]
        self.active = request.get("active")
        self.allowed = request["allowed"]
        self.choices = request.get("choices")
        self.budget_ms = request["budget_ms"]

    def intent(self, action, **args):
        return {"action": action, "args": args}

    def abstain(self):
        return {"abstain": True}


def run_agent(agent):
    """Accept a function or an object with decide(ctx) and optional hooks."""

    async def serve():
        init = receive()
        if init["type"] != "init" or init["protocol"] != "1.0":
            raise ValueError("expected init with protocol 1.0")
        if hasattr(agent, "on_start"):
            await maybe(agent.on_start(init))
        write({"type": "ready", "protocol": "1.0"})
        while True:
            m = receive()
            if m["type"] == "close":
                if hasattr(agent, "on_close"):
                    await maybe(agent.on_close(m.get("reason", "closed")))
                return
            if m["type"] != "decision_request":
                if hasattr(agent, "on_event"):
                    await maybe(agent.on_event(m))
                continue
            ctx = Context(m, init)
            try:
                proposal = (
                    await maybe(getattr(agent, "decide", agent)(ctx)) or ctx.abstain()
                )
                if not isinstance(proposal, dict):
                    raise TypeError("agent output")
            except Exception as exc:
                proposal = {"abstain": True, "reason": type(exc).__name__}
            ids = {k: m[k] for k in ("window_id", "epoch", "control_rev", "session_id")}
            write({**proposal, **ids, "based_on_seq": m["obs_seq"], "type": "proposal"})

    asyncio.run(serve())


class GameSession:
    """Override open/events/submit, release controls in interrupt and close.

    For an immediate effect submit returns result(status,...). For a continuing
    effect return None; subsequently yield self.result(...) from events().
    """

    async def open(self, config, seat):
        return self.plugin.meta["provides"]

    async def interrupt(self, request):
        if self.active and self.plugin.meta["clock"] != "turn":
            raise NotImplementedError("a continuous action must implement interrupt")

    async def close(self):
        pass

    def observe(self, view, tick=None):
        return {"type": "observation", "view": view, "tick": tick}

    def window(self, id, allowed=None):
        return {"type": "window", "window_id": str(id), "choices": allowed}

    def ended(self, score=None, reason="complete"):
        return {"type": "ended", "score": score, "reason": reason}

    def result(self, status="SUCCEEDED", reason="", evidence=None, command_id=None):
        return {
            "type": "result",
            "command_id": command_id or self.active,
            "status": status,
            "reason": reason,
            "evidence": evidence or {},
        }

    def _emit(self, m):
        if m["type"] == "observation":
            self.obs += 1
            m["obs_seq"] = self.obs
            if "base_seq" not in m:
                self.latest = dict(m)
            elif self.latest and m["base_seq"] == self.latest["obs_seq"]:
                self.latest = {
                    **self.latest,
                    "obs_seq": self.obs,
                    "tick": m.get("tick"),
                    "view": {**self.latest["view"], **m["view"]},
                }
            else:
                self.latest = None
            self.times[self.obs] = time.monotonic()
            if len(self.times) > 512:
                self.times.popitem(last=False)
        elif m["type"] == "window":
            self.window_id = m["window_id"]
            self.last_window = dict(m)
        elif m["type"] == "window_closed":
            self.window_id = None
        elif m["type"] == "result":
            if m["command_id"] == self.active:
                self.active = None
        self.seq += 1
        write({**m, "session_id": self.sid, "epoch": self.epoch, "seq": self.seq})

    async def _cancel_submit(self):
        task = getattr(self, "pending", None)
        if task and not task.done():
            task.cancel()
            done, _ = await asyncio.wait([task], timeout=1)
            if not done:
                raise TimeoutError("submit ignored cancellation")

    async def _release(self, m):
        rid = m.get("request_id")
        if rid and rid in self.releases:
            self._emit(self.releases[rid])
            return
        if not m.get("stop") and (
            m.get("expected_rev") != self.rev
            or self.active is not None
            and m.get("expected_task_id") != self.active
        ):
            self._emit(
                {
                    "type": "released",
                    "request_id": rid,
                    "active": self.active,
                    "control_rev": self.rev,
                    "reason": "STALE",
                }
            )
            return
        self.rev += 1
        old = self.active
        await self._cancel_submit()
        await self.interrupt(m)
        if old:
            self._emit(
                self.result("CANCELLED", m.get("reason", "interrupt"), command_id=old)
            )
        reply = {
            "type": "released",
            "request_id": rid,
            "control_rev": self.rev,
            "active": None,
        }
        if rid:
            self.releases[rid] = reply
            if len(self.releases) > 256:
                self.releases.popitem(last=False)
        self._emit(reply)

    async def _command(self, m):
        cid = m["command_id"]
        key = json.dumps(m, sort_keys=True)

        def ack(reason=""):
            return {
                "type": "ack",
                "status": "REJECTED" if reason else "ACCEPTED",
                "command_id": cid,
                "reason": reason,
            }

        if cid in self.seen:
            before, response = self.seen[cid]
            self._emit(response if key == before else ack("ID_CONFLICT"))
            return
        now = time.monotonic()
        try:
            if (
                m["control_rev"] != self.rev
                or self.active is not None
                or m.get("expected_active_id") is not None
            ):
                raise ValueError("BUSY_OR_STALE")
            if self.plugin.meta["clock"] == "turn" and (
                not self.window_id or self.window_id != m["window_id"]
            ):
                raise ValueError("WINDOW_CLOSED")
            if (now - self.times.get(m["based_on_seq"], float("-inf"))) * 1000 >= m[
                "start_within_ms"
            ]:
                raise ValueError("EXPIRED")
            spec = self.plugin.actions[m["action"]]
            if not set(spec.get("requires", [])).issubset(self.caps):
                raise ValueError("CAPABILITY_UNAVAILABLE")
            check_schema(m["args"], spec.get("parameters", {}))
            response = ack()
        except (KeyError, ValueError, TypeError) as exc:
            response = ack(str(exc))
        self.seen[cid] = (key, response)
        if len(self.seen) > 1024:
            self.seen.popitem(last=False)
        self._emit(response)
        if response["status"] == "REJECTED":
            return
        self.active = cid
        self.lease = now + 3
        self.deadline = now + m["run_timeout_ms"] / 1000
        self.window_id = None
        self.pending = asyncio.create_task(self._submit(m, cid, self.rev))
        # Let non-blocking handlers finish in this iteration. The reader and
        # watchdog stay available while a third-party coroutine awaits I/O.
        await asyncio.sleep(0)

    async def _submit(self, m, cid, revision):
        try:
            result = await self.submit(m)
        except Exception as exc:
            await self.interrupt({"reason": "unknown"})
            result = self.result("UNKNOWN", type(exc).__name__, command_id=cid)
        if self.active == cid and revision == self.rev and result is not None:
            if time.monotonic() >= min(self.deadline, self.lease):
                return
            self._emit(result)

    async def _commands(self):
        while True:
            m = await asyncio.to_thread(receive)
            kind = m["type"]
            if kind == "close":
                break
            if (
                m.get("epoch") != self.epoch
                or m.get("session_id", self.sid) != self.sid
            ):
                if kind == "command":
                    self._emit(
                        {
                            "type": "ack",
                            "status": "REJECTED",
                            "reason": "STALE",
                            "command_id": m["command_id"],
                        }
                    )
                continue
            async with self.lock:
                if kind == "interrupt":
                    await self._release(m)
                elif (
                    kind == "renew"
                    and m.get("control_rev") == self.rev
                    and m.get("command_id") == self.active
                ):
                    self.lease = time.monotonic() + 3
                elif kind == "command":
                    await self._command(m)
                elif kind == "resync" and self.latest:
                    self._emit(dict(self.latest))
                    if self.window_id is not None:
                        self._emit(dict(self.last_window))

    async def _events(self):
        async for event in self.events():
            async with self.lock:
                self._emit(event)
            if event["type"] == "ended":
                return

    async def _watch(self):
        while True:
            await asyncio.sleep(0.05)
            async with self.lock:
                if self.active and time.monotonic() > min(self.lease, self.deadline):
                    await self._release({"stop": True, "reason": "TIMEOUT"})

    async def _serve(self):
        m = receive()
        if m.get("type") != "init" or m.get("protocol") != "1.0":
            raise ValueError("expected init")
        self.plugin = Plugin(".")
        self.sid, self.epoch = m["session_id"], m["epoch"]
        self.match_id = m.get("match_id", self.sid)
        self.rev = self.seq = self.obs = 0
        self.latest = self.window_id = self.active = None
        self.seen, self.times, self.releases = (
            OrderedDict(),
            OrderedDict(),
            OrderedDict(),
        )
        self.lock = asyncio.Lock()
        tasks = []
        try:
            caps = await self.open(m["config"], m["seat"])
            self.caps = set(caps)
            self._emit({"type": "ready", "provides": caps, "control_rev": 0})
            tasks = [
                asyncio.create_task(f())
                for f in (self._events, self._commands, self._watch)
            ]
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for t in done:
                t.result()
        finally:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await self._cancel_submit()
            if self.active:
                await self.interrupt({"stop": True})
            await self.close()


def run_game(game):
    asyncio.run(game._serve())
