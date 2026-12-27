"""Optional local demo infrastructure. Nothing here is imported by Host or the SDK."""

import asyncio
import os
import shutil
import sys
import subprocess
from contextlib import asynccontextmanager
from openplayer.plugins import ROOT, HOME, load

MC = ROOT / "games/minecraft-java"
ST = ROOT / "games/stereotanks"
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def deps():
    p = HOME / "local.json"
    override = load(p) if p.is_file() else {}
    return {
        k: (ROOT / override.get(k, HOME / "deps" / k)).resolve()
        for k in ("node", "python", "tanks")
    }


def configure(name):
    paths = deps()
    if name == "minecraft":
        if (
            not (paths["node"] / "mineflayer").is_dir()
            and not (MC / "node_modules/mineflayer").is_dir()
        ):
            raise ValueError(
                "Missing dependencies. Run python play.py minecraft --install"
            )
        os.environ["NODE_PATH"] = str(paths["node"])
    elif name.startswith("tanks"):
        if (
            not (paths["python"] / "websockets").is_dir()
            or not (paths["tanks"] / "GameServer.exe").is_file()
        ):
            raise ValueError("Missing dependencies. Run python play.py tanks --install")
        os.environ["PYTHONPATH"] = os.pathsep.join(
            filter(None, [str(paths["python"]), os.getenv("PYTHONPATH")])
        )


def install(name, archive=None):
    p = deps()
    if name == "minecraft":
        npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
        if not npm:
            raise RuntimeError("Install Node.js 22+ with npm first")
        if (
            not (p["node"] / "mineflayer").is_dir()
            and not (MC / "node_modules/mineflayer").is_dir()
        ):
            subprocess.run(
                [npm, "ci", "--ignore-scripts", "--no-audit", "--no-fund"],
                cwd=MC,
                check=True,
            )
    elif name.startswith("tanks"):
        if sys.platform != "win32":
            raise ValueError(
                "Bundled launcher requires Windows x64. Use an existing StereoTanks server and CLI."
            )
        if not (p["python"] / "websockets").is_dir():
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pip",
                    "install",
                    "-r",
                    ST / "requirements.txt",
                    "--target",
                    p["python"],
                    "--no-deps",
                    "--disable-pip-version-check",
                ],
                check=True,
            )
        if not (p["tanks"] / "GameServer.exe").is_file():
            subprocess.run(
                [sys.executable, ST / "server.py", "--install", "--home", p["tanks"]]
                + (["--archive", archive] if archive else []),
                check=True,
            )


class Service:
    def __init__(self, argv, folder, log):
        self.argv, self.cwd, self.log = argv, folder, log

    async def start(self, marker):
        self.log.parent.mkdir(exist_ok=True, parents=True)
        with self.log.open("xb") as out:
            self.proc = subprocess.Popen(
                self.argv,
                cwd=self.cwd,
                stdin=subprocess.PIPE,
                stdout=out,
                stderr=subprocess.STDOUT,
                creationflags=FLAGS,
            )
        for _ in range(450):
            if self.proc.poll() is not None:
                raise RuntimeError(f"Local service exited. See {self.log}")
            if marker in self.log.read_bytes():
                return
            await asyncio.sleep(0.1)
        raise TimeoutError(f"Local service not ready. See {self.log}")

    def write(self, s):
        self.proc.stdin.write((s + "\n").encode())
        self.proc.stdin.flush()

    async def close(self):
        if not hasattr(self, "proc"):
            return
        if self.proc.poll() is None:
            self.proc.terminate()
        if self.proc.stdin:
            self.proc.stdin.close()
        await asyncio.to_thread(self.proc.wait)


@asynccontextmanager
async def serve(
    name, port, directory, *, human=False, corner=False, ticks=300, seed=130
):
    services = []

    async def start(argv, cwd, log, marker):
        svc = Service(argv, cwd, directory / log)
        services.append(svc)
        await svc.start(marker)
        return svc

    guide = None
    try:
        configure(name)
        if name == "minecraft":
            await start(
                ["node", "server.js", str(port)] + (["--corner"] if corner else []),
                MC,
                "server.log",
                b'"type":"listening"',
            )
            if not human:
                guide = await start(
                    ["node", "leader.js", str(port)],
                    MC,
                    "guide.log",
                    b'"type":"arrived"',
                )
        elif name.startswith("tanks"):
            home = deps()["tanks"]
            await start(
                [
                    str(home / "GameServer.exe"),
                    "--host",
                    "127.0.0.1",
                    "-p",
                    str(port),
                    "-n",
                    "4",
                    "-b",
                    "100",
                    "-t",
                    str(ticks),
                    "-s",
                    str(seed),
                    "-r",
                    "--replay-filepath",
                    str((directory / "match.json").resolve()),
                ],
                home,
                "server.log",
                b"Listening on http://127.0.0.1:",
            )
        yield guide
        if name.startswith("tanks") and not (directory / "match.json").is_file():
            await asyncio.sleep(0.5)
    finally:
        for svc in reversed(services):
            await svc.close()
