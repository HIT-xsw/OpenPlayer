"""Local CLI and embedding entry points."""

import argparse
import asyncio
import json
from pathlib import Path
import sys
import time
import urllib.request
import webbrowser

from .host import Room
from .plugins import (
    ROOT,
    HOME,
    Plugin,
    discover,
    register,
    registry,
    dump,
    load,
    negotiate,
)
from .trace import Replay
from .web import Console


def show(value):
    print(json.dumps(value, ensure_ascii=False, indent=2), flush=True)


def scenario(name, seat=None, agent=None, game_port=None):
    path = Path(name)
    config = load(path if path.is_file() else ROOT / "scenarios" / f"{name}.json")
    if bool(seat) != bool(agent):
        raise ValueError("Specify --seat and --agent together")
    if agent:
        selected = [s for s in config["seats"] if s["id"] == seat and "agent" in s]
        if len(selected) != 1:
            raise ValueError("select one AI seat")
        selected[0]["agent"] = agent
        selected[0].pop("agent_config", None)
    if game_port is not None:
        config.setdefault("connection", {})["port"] = game_port
    return config


def common(p):
    p.add_argument(
        "--port", type=int, default=8765, help="loopback console port, 0 for automatic"
    )
    p.add_argument("--seconds", type=float, help="wall time limit after connection")
    p.add_argument(
        "--open", action="store_true", help="open the local console in your browser"
    )


def runargs(p):
    common(p)
    p.add_argument("--seat")
    p.add_argument("--agent")
    p.add_argument("--game-port", type=int)
    p.add_argument("--no-console", action="store_true")
    p.add_argument("--stay", action="store_true", help="keep results open until Ctrl+C")
    p.add_argument("--record", type=Path, help="new run directory")


async def start_console(room, a):
    headless = getattr(a, "no_console", False)
    console = Console(room, headless)
    url = await console.start(a.port)
    print(f"Local CLI control on port {console.port}" if headless else url, flush=True)
    if a.open and not headless:
        webbrowser.open(url)
    return console


async def run(room, a):
    console = None
    result = 0
    try:
        print(f"Run {room.id} -> {room.path}", flush=True)
        await room.start()
        console = await start_console(room, a)
        end = time.monotonic() + a.seconds if a.seconds else None
        reported = set()
        while not room.stop.is_set():
            done = True
            for s in room.seats.values():
                if s.status == "BLOCKED" and s.id not in reported:
                    print(f"{s.id}: {s.error}", file=sys.stderr, flush=True)
                    reported.add(s.id)
                if s.status not in ("ENDED", "EXTERNAL", "BLOCKED"):
                    done = False
            if done and not a.stay or (end and time.monotonic() >= end):
                break
            await asyncio.sleep(0.15)
        for s in room.seats.values():
            if not s.external:
                print(
                    s.id,
                    s.status,
                    s.score if s.score is not None else "",
                    s.error,
                    flush=True,
                )
                if s.status == "BLOCKED" or getattr(s, "abnormal", False):
                    result = 1
        return result
    finally:
        if console:
            await console.close()
        if room.running:
            await room.close()


async def replay(a):
    room = Replay(a.path)
    console = await start_console(room, a)
    try:
        await asyncio.sleep(a.seconds) if a.seconds else await asyncio.Event().wait()
    finally:
        await console.close()


def main():
    parser = argparse.ArgumentParser(prog="openplayer")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("run")
    p.add_argument("scenario")
    runargs(p)
    p = sub.add_parser("replay")
    p.add_argument("path", type=Path)
    common(p)
    p = sub.add_parser("control")
    p.add_argument("seat")
    p.add_argument("action")
    p.add_argument("--args", default="{}")
    p.add_argument("--port", type=int, default=8765)
    p = sub.add_parser("plugin")
    p.add_argument("operation", choices=["add", "list", "remove"])
    p.add_argument("name", nargs="?")
    p = sub.add_parser("validate")
    p.add_argument("path", type=Path)
    p = sub.add_parser("check")
    p.add_argument("--game", required=True)
    p.add_argument("--agent", required=True)
    for key in ("inspect", "init", "test"):
        p = sub.add_parser(key)
        p.add_argument("kind", choices=["game", "agent"])
        p.add_argument("name")
        if key == "init":
            p.add_argument(
                "--template",
                choices=["python", "python-turn", "node"],
                default="python",
            )
            p.add_argument("--dest", type=Path)
        if key == "test":
            p.add_argument("--driver", choices=["scripted"], default="scripted")
            p.add_argument("--fixture")
    a = parser.parse_args()
    if a.cmd == "run":
        return asyncio.run(
            run(Room(scenario(a.scenario, a.seat, a.agent, a.game_port), a.record), a)
        )
    if a.cmd == "control":
        key = load(HOME / "control" / f"{a.port}.json")["session"]
        req = urllib.request.Request(
            f"http://127.0.0.1:{a.port}/api/control",
            json.dumps(
                dict(seat=a.seat, action=a.action, args=json.loads(a.args))
            ).encode(),
            {"X-OpenPlayer": key, "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=50) as r:
                show(json.load(r))
        except urllib.error.HTTPError as exc:
            raise ValueError(exc.read().decode()) from None
    elif a.cmd == "replay":
        return asyncio.run(replay(a))
    elif a.cmd == "validate":
        p = Plugin(a.path)
        p.launch()
        show(p.info())
    elif a.cmd == "plugin":
        if a.operation == "list":
            show([p.info() for p in discover().values()])
        elif not a.name:
            parser.error("path or id required")
        elif a.operation == "add":
            show(register(a.name).info())
        else:
            data = registry()
            data.pop(a.name)
            dump(HOME / "plugins.json", data)
    elif a.cmd == "check":
        plugins = discover()
        caps, actions = negotiate(plugins[a.game], plugins[a.agent])
        show(dict(capabilities=caps, actions=list(actions)))
    elif a.cmd == "init":
        from .dev import create

        print(create(a))
    else:
        p = discover()[a.name]
        if p.kind != a.kind:
            parser.error("wrong plugin kind")
        if a.cmd == "inspect":
            show(
                {
                    **p.meta,
                    "config_schema": p.config_schema,
                    "seat_schema": p.seat_schema,
                }
            )
        else:
            from .dev import probe

            show(asyncio.run(probe(p, a.fixture)))


def entry():
    try:
        return main()
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError, KeyError, RuntimeError, TypeError, EOFError) as exc:
        print(f"OpenPlayer: {exc or type(exc).__name__}", file=sys.stderr)
        return 2
