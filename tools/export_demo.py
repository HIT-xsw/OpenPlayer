"""Export a portable, read-only viewer from the two bundled Host recordings."""

import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]


def session(name, seat):
    folder = ROOT / "examples/replays" / name
    summary = json.loads((folder / "summary.json").read_bytes())
    raw = (folder / "events.jsonl").read_bytes()
    if hashlib.sha256(raw).hexdigest() != summary["sha256"]:
        raise ValueError("recording digest mismatch")
    rows = [json.loads(line) for line in raw.splitlines()]
    frames = [
        {
            "ms": r["ms"],
            "id": r["seat"],
            "tick": r["detail"]["tick"],
            "view": r["detail"]["view"],
        }
        for r in rows
        if r["type"] == "observation"
    ]
    events = [r for r in rows if r["type"] in ("command", "result", "ended", "control")]
    previous = {}
    for f in frames:
        grid = f["view"].get("stereotanks.grid@1")
        if grid:
            action = grid["input"]["action"]
            if (
                action != previous.get(f["id"])
                or action == "fire"
                or f["tick"] % 10 == 0
            ):
                events.append(
                    dict(
                        seat=f["id"],
                        ms=f["ms"],
                        type="input",
                        action=action,
                        tick=f["tick"],
                    )
                )
            previous[f["id"]] = action
    events.sort(key=lambda e: e["ms"])
    return dict(
        game=summary["game"],
        match=summary["match_id"],
        seat=seat,
        frames=frames,
        events=events,
        duration=summary["duration_ms"],
        start=frames[0]["ms"],
    )


def export(out):
    data = [session("minecraft", "bot"), session("tanks", "blue-heavy")]
    template = (ROOT / "tools/viewer.html").read_text(encoding="utf8")
    html = template.replace(
        "/*PROFILES*/", (ROOT / "console/profiles.js").read_text(encoding="utf8")
    )
    html = html.replace(
        "/*RECORDINGS*/",
        json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace(
            "<", "\\u003c"
        ),
    )
    out.write_text(html, encoding="utf8")


if __name__ == "__main__":
    export(Path(sys.argv[1] if len(sys.argv) > 1 else "OpenPlayer-demo.html"))
