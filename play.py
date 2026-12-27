"""Start a local upstream game, OpenPlayer and optional web console."""

import argparse
import asyncio
from pathlib import Path
import sys
import subprocess
from openplayer.cli import run, runargs, scenario
from openplayer.plugins import HOME
from openplayer.host import Room
from localgames import serve, install, deps


async def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "game",
        choices=["minecraft", "tanks", "tanks-human", "demo", "cards"],
        nargs="?",
        default="demo",
    )
    p.add_argument(
        "--human", action="store_true", help="leave leader slot to the game client"
    )
    p.add_argument(
        "--corner",
        action="store_true",
        help="add an obstacle to the Minecraft test map",
    )
    p.add_argument(
        "--leader", help="authorized Minecraft player's name (implies --human)"
    )
    p.add_argument(
        "--patrol",
        action="store_true",
        help="let Guide walk back and forth in Minecraft",
    )
    p.add_argument("--ticks", type=int, default=300)
    p.add_argument("--seed", type=int, default=130)
    p.add_argument(
        "--install", action="store_true", help="install missing game dependencies first"
    )
    p.add_argument(
        "--archive", type=Path, help="local StereoTanks release ZIP for --install"
    )
    runargs(p)
    a = p.parse_args()
    if a.game == "tanks-human":
        a.game, a.human = "tanks", True
    if a.ticks < 1:
        p.error("ticks must be positive")
    if a.install:
        install(a.game, a.archive)
    name = ("tanks-human" if a.human else "tanks-bots") if a.game == "tanks" else a.game
    cfg = scenario(name, a.seat, a.agent, a.game_port)
    if a.leader:
        if a.game != "minecraft":
            p.error("--leader only applies to minecraft")
        a.human = True
        cfg["seats"][0]["username"] = cfg["seats"][1]["leader"] = a.leader
    room = Room(cfg, a.record)
    port = cfg.get("connection", {}).get("port")
    if a.human:
        if a.game == "tanks":
            print("Join as team blue, LIGHT via", deps()["tanks"], flush=True)
        elif a.game == "minecraft":
            print(
                "Join as",
                a.leader or "Guide",
                "with an authorized Java 1.16.5 client",
                flush=True,
            )
    if port:
        print(f"Local {name} server at 127.0.0.1:{port}", flush=True)
    d = HOME / "servers" / room.id
    if a.game == "tanks":
        cfg["server_replay"] = str(Path("servers") / room.id / "match.json")
        cfg["seed"], cfg["ticks"] = a.seed, a.ticks
        print("Server replay on completion:", d / "match.json", flush=True)
    async with serve(
        a.game, port, d, human=a.human, corner=a.corner, ticks=a.ticks, seed=a.seed
    ) as guide:

        async def patrol():
            import itertools

            for target in itertools.cycle(("left", "right")):
                await asyncio.sleep(7)
                guide.write(target)

        task = asyncio.create_task(patrol()) if guide and a.patrol else None
        try:
            return await run(room, a)
        finally:
            if task:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)


if __name__ == "__main__":
    try:
        sys.exit(asyncio.run(main()))
    except KeyboardInterrupt:
        sys.exit(130)
    except (
        OSError,
        KeyError,
        RuntimeError,
        ValueError,
        subprocess.CalledProcessError,
    ) as exc:
        sys.exit(f"OpenPlayer: {exc}")
