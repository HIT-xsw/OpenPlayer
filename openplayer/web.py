"""Loopback-only console. No framework or CDN required."""

import asyncio
import json
import secrets
from urllib.parse import urlsplit
from .plugins import ROOT, HOME, loads, dump

ASSETS = {
    "/": ("index.html", "text/html"),
    "/console.css": ("console.css", "text/css"),
    "/profiles.js": ("profiles.js", "text/javascript"),
    "/console.js": ("console.js", "text/javascript"),
}
SECURITY = (
    "Connection: close\r\nCache-Control: no-store\r\nX-Content-Type-Options: nosniff\r\n"
    "Content-Security-Policy: default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; img-src 'self' data:\r\n"
)


def encode(obj):
    return json.dumps(
        obj, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode()


class Console:
    def __init__(self, room, headless=False):
        self.room = room
        self.headless = headless
        self.key = secrets.token_urlsafe(32)
        self.clients = set()

    async def start(self, port):
        self.listener = await asyncio.start_server(
            self.handle, "127.0.0.1", port, limit=16384
        )
        self.port = self.listener.sockets[0].getsockname()[1]
        self.url = f"http://127.0.0.1:{self.port}/?join={self.key}"
        self.keyfile = HOME / "control" / f"{self.port}.json"
        dump(self.keyfile, {"session": self.key})
        self.keyfile.chmod(0o600)
        return self.url

    async def close(self):
        self.keyfile.unlink(missing_ok=True)
        self.listener.close()
        await self.listener.wait_closed()
        tasks = list(self.clients)
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def handle(self, reader, writer):
        task = asyncio.current_task()
        self.clients.add(task)

        def response(code, data, kind="application/json", extra=""):
            body = data if isinstance(data, bytes) else encode(data)
            head = (
                f"HTTP/1.1 {code}\r\n{SECURITY}Content-Type: {kind}; charset=utf-8\r\n"
                f"{extra}Content-Length: {len(body)}\r\n\r\n"
            )
            writer.write(head.encode() + body)

        try:
            async with asyncio.timeout(5):
                header = await reader.readuntil(b"\r\n\r\n")
                start, *lines = header.decode("latin1").split("\r\n")
                method, url, _ = start.split()
                path = urlsplit(url).path
                headers = {}
                for line in lines:
                    if line:
                        key, value = line.split(":", 1)
                        key = key.lower()
                        if key in headers:
                            raise ValueError("duplicate header")
                        headers[key] = value.strip()
                hosts = (f"127.0.0.1:{self.port}", f"localhost:{self.port}")
                if (
                    headers.get("host") not in hosts
                    or (
                        "origin" in headers
                        and headers["origin"] != "http://" + headers["host"]
                    )
                    or headers.get("sec-fetch-site") in ("cross-site", "same-site")
                ):
                    return response(
                        "403 Forbidden", {"ok": False, "error": "local access only"}
                    )
                cookie = f"op{self.port}={self.key}"
                if (
                    not self.headless
                    and method == "GET"
                    and url == f"/?join={self.key}"
                ):
                    return response(
                        "303 See Other",
                        b"",
                        extra=(
                            f"Location: /\r\nSet-Cookie: {cookie}; HttpOnly; Path=/; SameSite=Strict\r\nReferrer-Policy: no-referrer\r\n"
                        ),
                    )
                token = headers.get("x-openplayer", "")
                if (
                    method == "GET"
                    and (
                        self.headless
                        or cookie not in headers.get("cookie", "").split("; ")
                    )
                ) or (
                    method == "POST"
                    and not secrets.compare_digest(token.encode(), self.key.encode())
                ):
                    return response(
                        "403 Forbidden",
                        {
                            "ok": False,
                            "error": "Open the session link printed by OpenPlayer",
                        },
                    )
                if method == "POST" and path in ("/api/control", "/api/playback"):
                    operation = "control" if path == "/api/control" else "playback"
                    if headers.get("content-type", "").split(";")[
                        0
                    ] != "application/json" or not hasattr(self.room, operation):
                        return response(
                            "403 Forbidden",
                            {"ok": False, "error": "read only or missing header"},
                        )
                    size = int(headers.get("content-length", 0))
                    if not 0 < size <= 65536:
                        raise ValueError("invalid content length")
                    data = loads((await reader.readexactly(size)).decode())
                    if path == "/api/playback" and isinstance(data, dict):
                        self.room.playback(data.get("ms"), data.get("playing"))
                        return response("200 OK", {"ok": True})
                    if not isinstance(data, dict) or not all(
                        isinstance(data.get(k), str) for k in ("seat", "action")
                    ):
                        raise ValueError("seat and action required")
                    if not isinstance(data.get("args", {}), dict):
                        raise ValueError("expected object args")
                elif method != "GET":
                    return response("405 Method Not Allowed", {"ok": False})
            if method == "POST":
                await self.room.control(
                    data["seat"], data["action"], data.get("args", {})
                )
                response("200 OK", {"ok": True})
            elif path in ASSETS:
                name, mime = ASSETS[path]
                body = (ROOT / "console" / name).read_bytes()
                if path == "/":
                    tag = f'<meta name="openplayer-session" content="{self.key}">'
                    body = body.replace(b"<head>", b"<head>" + tag.encode(), 1)
                response("200 OK", body, mime)
            elif path == "/api/state":
                response("200 OK", self.room.state())
            elif path == "/api/export":
                if hasattr(self.room, "trace") and not self.room.trace.file.closed:
                    self.room.trace.file.flush()
                with (self.room.path / "events.jsonl").open("rb") as f:
                    size = f.seek(0, 2)
                    f.seek(0)
                    writer.write(
                        (
                            f"HTTP/1.1 200 OK\r\n{SECURITY}Content-Type: application/x-ndjson\r\n"
                            "Content-Disposition: attachment; filename=events.jsonl\r\n"
                            f"Content-Length: {size}\r\n\r\n"
                        ).encode()
                    )
                    while size:
                        chunk = f.read(min(size, 65536))
                        if not chunk:
                            break
                        writer.write(chunk)
                        size -= len(chunk)
                        await writer.drain()
            elif path == "/api/stream":
                writer.write(
                    (
                        f"HTTP/1.1 200 OK\r\n{SECURITY}Content-Type: text/event-stream\r\n\r\n"
                    ).encode()
                )
                while not reader.at_eof():
                    writer.write(b"data: " + encode(self.room.state()) + b"\n\n")
                    await writer.drain()
                    await asyncio.sleep(0.2 if hasattr(self.room, "playback") else 0.35)
            else:
                response("404 Not Found", {"ok": False})
            await writer.drain()
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        except (
            ValueError,
            KeyError,
            RuntimeError,
            TypeError,
            asyncio.LimitOverrunError,
            TimeoutError,
        ) as exc:
            response(
                "400 Bad Request",
                {"ok": False, "error": str(exc) or type(exc).__name__},
            )
        finally:
            self.clients.discard(task)
            writer.close()
            try:
                await writer.wait_closed()
            except ConnectionError:
                pass
