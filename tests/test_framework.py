import asyncio
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
from collections import OrderedDict

from openplayer.cli import scenario
from openplayer.host import Room
from openplayer.plugins import Plugin, discover, dump, negotiate, check_schema
from openplayer.sdk import GameSession
from openplayer.trace import Replay, clean
from openplayer.web import Console
from openplayer.dev import probe

TEAM = "org.openplayer.squadmate"
FOLLOW = "coop.follow@1"


async def until(test, timeout=10):
    async with asyncio.timeout(timeout):
        while not test():
            await asyncio.sleep(0.01)


class Compatibility(unittest.TestCase):
    def test_capabilities(self):
        p = discover()
        for name in ["minecraft-java", "stereotanks"]:
            g = p["org.openplayer." + name]
            with self.assertRaisesRegex(ValueError, "INCOMPATIBLE"):
                negotiate(g, p[TEAM], live=["coop.squad@2"])
            caps, actions = negotiate(g, p[TEAM], live=["coop.squad@1"])
            self.assertEqual(set(actions), {FOLLOW, "coop.rally@1", "coop.hold@1"})
            with self.assertRaisesRegex(ValueError, "INCOMPATIBLE"):
                negotiate(g, p[TEAM], allow=[FOLLOW])
        with self.assertRaisesRegex(ValueError, "coop.squad@1"):
            negotiate(p["demo.cards"], p[TEAM])

    def test_schema(self):
        with self.assertRaises(ValueError):
            check_schema(True, {"type": "integer"})
        with self.assertRaises(ValueError):
            Room(scenario("minecraft", game_port=1))
        with self.assertRaises(ValueError):
            Room(scenario("tanks-human", "blue-light", TEAM))
        with tempfile.TemporaryDirectory() as d:
            dump(Path(d) / "plugin.json", dict(discover()[TEAM].meta, protocol="2.0"))
            with self.assertRaisesRegex(ValueError, "protocol"):
                Plugin(d)

    def test_redaction(self):
        value = clean(
            dict(chat="no", hand=[11], api_key="sk-xxx", msg="Bearer xxxx", visible=3)
        )
        self.assertEqual(value["visible"], 3)
        for secret in ["no", "11", "xxx"]:
            self.assertNotIn(secret, json.dumps(value))


class HostTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name)

    async def open(self, cfg, plugins=None):
        r = Room(cfg, self.path / "run", plugins)
        self.addAsyncCleanup(r.close)
        await r.start()
        return r

    async def test_cards_closed_world(self):
        r = await self.open(scenario("cards"))
        await until(lambda: all(s.status == "ENDED" for s in r.seats.values()))
        await r.close()
        self.assertEqual([s.score for s in r.seats.values()], [12, 15, 18])
        events = [
            json.loads(e)
            for e in (r.path / "events.jsonl").read_text(encoding="utf8").splitlines()
        ]
        turns = [
            (e["seat"], e["detail"]["window_id"])
            for e in events
            if e["type"] == "decision_request"
        ]
        self.assertEqual(turns, [(f"p{i % 3}", str(i)) for i in range(9)])
        for e in events:
            if e["type"] == "window":
                self.assertNotIn("choices", e["detail"])
            if e["type"] == "observation":
                self.assertEqual(
                    e["detail"]["view"]["cards.turn@1"]["hand"], "[redacted]"
                )
        rep = Replay(r.path)
        self.assertTrue(rep.state()["replay"])
        rep.playback(0, False)
        self.assertFalse(rep.state()["playing"])
        self.assertIsNone(rep.state()["seats"][0]["score"])
        with (r.path / "events.jsonl").open("ab") as f:
            f.write(b"\n")
        with self.assertRaisesRegex(ValueError, "checksum"):
            Replay(r.path)

    async def test_stop_resume_reconnect(self):
        r = await self.open(scenario("demo"))
        s = r.seats["pilot"]
        await until(lambda: s.active)
        self.assertEqual(s.active["action"], FOLLOW)
        await r.control(s.id, "hold")
        await until(lambda: s.status == "WAITING")
        await r.control(s.id, "resume")
        await until(lambda: s.active)
        await r.control(s.id, "stop")
        with self.assertRaisesRegex(ValueError, "unlock"):
            await r.control(s.id, "follow")
        rev = s.rev
        await r.control(s.id, "stop")
        self.assertEqual(s.rev, rev)
        await r.control(s.id, "unlock")
        self.assertFalse(s.active)
        with self.assertRaisesRegex(ValueError, "INVALID_TARGET"):
            await r.control(s.id, "rally", {"target": "other"})
        await r.control(s.id, "rally")
        await until(lambda: s.status == "WAITING")
        self.assertTrue(s.view["coop.squad@1"]["in_range"])
        await r.control(s.id, "disconnect")
        await r.control(s.id, "bind", {"leader": "p2"})
        await r.control(s.id, "connect")
        await until(lambda: s.active)
        self.assertEqual(s.epoch, 2)

    async def test_late_agent_cannot_override_owner(self):
        p = discover()
        dump(self.path / "plugin.json", dict(p[TEAM].meta, id="test.slow"))
        (self.path / "main.py").write_text(
            "import time\nfrom openplayer.sdk import run_agent\n"
            "def act(ctx):\n time.sleep(.35)\n return ctx.intent('coop.follow@1',target='p2')\n"
            "run_agent(act)\n",
            encoding="utf8",
        )
        p["test.slow"] = Plugin(self.path)
        r = await self.open(scenario("demo", "pilot", "test.slow"), p)
        s = r.seats["pilot"]
        await until(lambda: s.counts["decisions"] == 1)
        tick = s.tick
        await r.control(s.id, "stop")
        await until(lambda: s.counts["rejected"] == 1)
        self.assertGreaterEqual(s.tick - tick, 2)
        self.assertFalse(r.trace.counts["command"])
        self.assertEqual(s.status, "STOPPED")

    async def test_same_policy_two_recordings(self):
        p = discover()[TEAM]
        for f in ["minecraft/rally", "stereotanks/rally"]:
            reply = await probe(p, f)
            self.assertEqual(
                reply["proposals"], [dict(action=FOLLOW, args={"target": "p2"})]
            )
        self.assertEqual(
            (await probe(p, p.path / "fixtures/lost.jsonl"))["proposals"],
            [{"abstain": True}],
        )

    async def test_tool_caller_loopback(self):
        requests = []

        async def handler(reader, writer):
            head = await reader.readuntil(b"\r\n\r\n")
            length = int(
                next(
                    s.split(b":")[-1]
                    for s in head.splitlines()
                    if s.lower().startswith(b"content-length:")
                )
            )
            req = json.loads(await reader.readexactly(length))
            requests.append(req)
            name = next(
                t["function"]["name"]
                for t in req["tools"]
                if FOLLOW in t["function"]["description"]
            )
            choice = {
                "message": {
                    "tool_calls": [
                        {
                            "function": {
                                "name": name,
                                "arguments": json.dumps({"target": "p2"}),
                            }
                        }
                    ]
                }
            }
            reply = json.dumps(
                {
                    "choices": [choice],
                    "usage": {"prompt_tokens": 40, "completion_tokens": 5},
                }
            ).encode()
            writer.write(
                f"HTTP/1.1 200 OK\r\nContent-Length: {len(reply)}\r\nConnection: close\r\n\r\n".encode()
                + reply
            )
            await writer.drain()
            writer.close()
            await writer.wait_closed()

        server = await asyncio.start_server(handler, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        cfg = scenario("demo", "pilot", "org.openplayer.tool-caller")
        cfg["seats"][0]["agent_config"] = dict(
            dry_run=False,
            endpoint=f"http://127.0.0.1:{port}/v1/chat/completions",
            max_calls=1,
            model="offline-test",
        )
        with patch.dict("os.environ", {"OPENPLAYER_API_KEY": ""}):
            async with server:
                r = await self.open(cfg)
                s = r.seats["pilot"]
                await until(lambda: s.active)
                self.assertEqual(s.active["action"], FOLLOW)
                self.assertEqual(s.counts["input_tokens"], 40)
                await r.control("pilot", "hold")
                await until(lambda: s.status == "WAITING")
                await r.control("pilot", "resume")
                await until(lambda: r.trace.counts["exhausted"])
                self.assertEqual(len(requests), 1)

    async def test_illegal_card_recovery(self):
        p = discover()
        dump(
            self.path / "plugin.json",
            dict(p["demo.cards-player"].meta, id="test.retry"),
        )
        (self.path / "main.py").write_text(
            "from openplayer.sdk import run_agent\nfirst=True\ndef act(ctx):\n"
            " global first\n if first:\n  first=False\n  return ctx.intent('cards.play@1',card=2)\n"
            " return ctx.intent('cards.play@1',card=min(ctx.choices))\nrun_agent(act)\n",
            encoding="utf8",
        )
        p["test.retry"] = Plugin(self.path)
        r = await self.open(scenario("cards", "p0", "test.retry"), p)
        await until(lambda: all(s.status == "ENDED" for s in r.seats.values()))
        self.assertEqual([s.score for s in r.seats.values()], [12, 15, 18])
        self.assertEqual(r.seats["p0"].counts["rejected"], 1)

    async def test_console(self):
        r = await self.open(scenario("demo"))
        c = Console(r)
        await c.start(0)
        self.addAsyncCleanup(c.close)
        await until(lambda: r.seats["pilot"].active)

        async def post(extras):
            reader, writer = await asyncio.open_connection("127.0.0.1", c.port)
            body = b'{"seat":"pilot","action":"stop"}'
            writer.write(
                (
                    f"POST /api/control HTTP/1.1\r\nHost: 127.0.0.1:{c.port}\r\n"
                    f"Content-Type: application/json\r\n{extras}Content-Length: {len(body)}\r\n\r\n"
                ).encode()
                + body
            )
            data = await reader.read()
            writer.close()
            await writer.wait_closed()
            return data.split(b" ")[1]

        self.assertEqual(await post(""), b"403")
        self.assertEqual(
            await post("X-OpenPlayer: 1\r\nOrigin: http://example.org\r\n"), b"403"
        )
        self.assertEqual(await post("X-OpenPlayer: 1\r\n"), b"403")
        self.assertEqual(await post(f"X-OpenPlayer: {c.key}\r\n"), b"200")
        self.assertEqual(r.seats["pilot"].status, "STOPPED")

    async def test_delta_and_old_epoch(self):
        p = discover()
        dump(self.path / "plugin.json", dict(p["demo.training"].meta, id="test.delta"))
        (self.path / "main.py").write_text(
            "from openplayer.sdk import receive,write\n"
            "msg=receive()\nwrite(dict(type='ready',provides=['coop.squad@1']))\n"
            "def emit(**kw): write(dict(type='observation',view=dict(value=kw['obs_seq']),**kw))\n"
            "emit(obs_seq=10)\nemit(obs_seq=12,base_seq=11)\n"
            "while True:\n m=receive()\n if m['type']=='close':break\n"
            " if m['type']=='resync':emit(obs_seq=13);emit(obs_seq=14,epoch=0)\n",
            encoding="utf8",
        )
        p["test.delta"] = Plugin(self.path)
        r = await self.open(
            dict(scenario("demo", "pilot", "demo.abstain"), game="test.delta"), p
        )
        await until(lambda: r.trace.counts["stale"])
        self.assertEqual(r.seats["pilot"].view, {"value": 13})
        self.assertEqual(r.trace.counts["resync"], 1)


class Lifecycle(unittest.IsolatedAsyncioTestCase):
    async def test_interrupt_pending_submit(self):
        class Slow(GameSession):
            async def submit(self, m):
                await asyncio.sleep(10)
                return self.result()

            async def interrupt(self, m):
                self.stopped = True

        g = Slow()
        g.plugin = discover()["demo.training"]
        g.active = None
        g.seq = g.rev = g.obs = 0
        g.sid = "a"
        g.epoch = 1
        g.caps = {"coop.squad@1"}
        g.seen, g.times, g.releases = (
            OrderedDict(),
            OrderedDict({1: time.monotonic()}),
            OrderedDict(),
        )
        cmd = dict(
            command_id="c",
            control_rev=0,
            action=FOLLOW,
            args={},
            based_on_seq=1,
            start_within_ms=1000,
            run_timeout_ms=500,
        )
        out = []
        with patch("openplayer.sdk.write", out.append):
            async with asyncio.timeout(2):
                await g._command(cmd)
                await g._release(dict(stop=True, request_id="i"))
        self.assertTrue(g.pending.cancelled() and g.stopped)
        self.assertEqual([e["type"] for e in out], ["ack", "result", "released"])
        self.assertEqual(out[1]["status"], "CANCELLED")

    async def test_dedup_window_and_expiry(self):
        class Test(GameSession):
            submitted = 0

            async def submit(self, m):
                self.submitted += 1
                return self.result()

        g = Test()
        g.plugin = discover()["demo.cards"]
        g.caps = {"cards.turn@1"}
        g.active = None
        g.seq = g.rev = g.obs = 0
        g.sid = "a"
        g.epoch = 1
        g.window_id = "0"
        g.seen, g.times, g.releases = OrderedDict(), OrderedDict({1: 0}), OrderedDict()
        cmd = dict(
            command_id="c",
            control_rev=0,
            action="cards.play@1",
            window_id="0",
            args={"card": 1},
            based_on_seq=1,
            start_within_ms=100,
            run_timeout_ms=500,
        )
        out = []
        with (
            patch("openplayer.sdk.write", out.append),
            patch("openplayer.sdk.time") as clock,
        ):
            clock.monotonic.return_value = 0.08
            await g._command(cmd)
            await g._command(cmd)
            self.assertEqual(out[-1]["status"], "ACCEPTED")
            await g._command(dict(cmd, args={"card": 2}))
            self.assertEqual(out[-1]["reason"], "ID_CONFLICT")
            await g._command(dict(cmd, command_id="d"))
            self.assertEqual(out[-1]["reason"], "WINDOW_CLOSED")
            g.window_id = "0"
            clock.monotonic.return_value = 0.105
            await g._command(dict(cmd, command_id="e"))
            self.assertEqual(out[-1]["reason"], "EXPIRED")
            self.assertEqual(g.submitted, 1)


if __name__ == "__main__":
    unittest.main()
