"""Shell-free, per-seat transports. Plugin stdout is exclusively UTF-8 JSON Lines."""

import asyncio
import json
import os
import subprocess
from .plugins import ROOT, HOME, loads, load


class Child:
    def __init__(self, plugin):
        self.plugin = plugin
        self.proc = None
        self.lock = asyncio.Lock()
        self.stderr = None
        self.diagnostics = []

    async def start(self):
        allowed = {
            "PATH",
            "PATHEXT",
            "HOME",
            "USERPROFILE",
            "SYSTEMROOT",
            "COMSPEC",
            "WINDIR",
            "TEMP",
            "TMP",
            "LANG",
            "LC_ALL",
            "NODE_PATH",
            "APPDATA",
            "LOCALAPPDATA",
            "PROGRAMFILES",
            "PROGRAMFILES(X86)",
            "PYTHONPATH",
            "HOMEDRIVE",
            "HOMEPATH",
            "SYSTEMDRIVE",
        }
        allowed.update(n.upper() for n in self.plugin.meta.get("env", []))
        env = {k: v for k, v in os.environ.items() if k.upper() in allowed}
        env.update(
            PYTHONUTF8="1",
            PYTHONUNBUFFERED="1",
            PYTHONDONTWRITEBYTECODE="1",
            PYTHONPATH=os.pathsep.join(
                filter(None, [str(ROOT), env.get("PYTHONPATH")])
            ),
        )
        # Optional per-workspace library directories, also for direct CLI connects.
        if (HOME / "local.json").is_file():
            config = load(HOME / "local.json")
            for key, variable in (("node", "NODE_PATH"), ("python", "PYTHONPATH")):
                if key in config:
                    env[variable] = os.pathsep.join(
                        filter(
                            None,
                            (env.get(variable), str((ROOT / config[key]).resolve())),
                        )
                    )
        elif (HOME / "deps/python").is_dir():
            env["PYTHONPATH"] += os.pathsep + str(HOME / "deps/python")
        creation = asyncio.create_task(
            asyncio.create_subprocess_exec(
                *self.plugin.launch(),
                cwd=self.plugin.path,
                env=env,
                limit=2**20,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        )
        try:
            self.proc = await asyncio.shield(creation)
        except asyncio.CancelledError:
            # Cancellation during Windows pipe setup must still reap the child.
            self.proc = await creation
            await self.close()
            raise
        self.stderr = asyncio.create_task(self._log())

    async def _log(self):
        while chunk := await self.proc.stderr.read(2048):
            self.diagnostics = (self.diagnostics + [chunk.decode("utf-8", "replace")])[
                -4:
            ]

    async def send(self, kind, **data):
        data["type"] = kind
        line = (
            json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
            + "\n"
        ).encode()
        if len(line) > 2**20:
            raise ValueError("frame exceeds 1 MiB")
        async with self.lock:
            if not self.proc or self.proc.returncode is not None:
                raise EOFError(f"{self.plugin.id} offline")
            self.proc.stdin.write(line)
            async with asyncio.timeout(1):
                await self.proc.stdin.drain()

    async def read(self):
        line = await self.proc.stdout.readline()
        if not line:
            raise EOFError(
                f"{self.plugin.id} exited; inspect plugin dependencies and configuration"
            )
        m = loads(line.decode("utf-8"))
        if not isinstance(m, dict) or not isinstance(m.get("type"), str):
            raise ValueError("invalid protocol envelope")
        return m

    async def close(self):
        if not self.proc:
            return
        try:
            if self.proc.returncode is None:
                await self.send("close")
                self.proc.stdin.close()
                await asyncio.wait_for(self.proc.wait(), 1.5)
        except (EOFError, OSError, asyncio.TimeoutError):
            if self.proc.returncode is None:
                try:
                    self.proc.kill()
                except ProcessLookupError:
                    pass
        await self.proc.wait()
        if self.proc.stdin:
            self.proc.stdin.close()
            try:
                await self.proc.stdin.wait_closed()
            except OSError:
                pass
        if self.stderr:
            await self.stderr
