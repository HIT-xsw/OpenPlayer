"""StereoTanks player client. One session, one WebSocket, one writer."""
import asyncio
import json
import math
import time
from urllib.parse import urlencode

from openplayer.sdk import GameSession, check_schema, run_game, write
from tactics import Frame, NAMES, NO_INPUT

PING, PONG, ACCEPTED, REJECTED = 0x11, 0x12, 0x13, 0x1C
LOBBY, REQUEST_LOBBY, STATE, READY = 0x29, 0x22, 0x3A, 0x35
STARTING, IN_PROGRESS, FINISHED, REQUEST_STATUS = 0x52, 0x54, 0x5D, 0x57
FOLLOW, RALLY, HOLD, GUARD = "coop.follow@1", "coop.rally@1", "coop.hold@1", "stereotanks.guard@1"


def scores(data):
    return {t["name"]: t["score"] for t in data["teams"] if t.get("score") is not None}


class Player(GameSession):
    socket = None
    plan = None
    last_tick = None
    roster = None

    async def send(self, kind, payload=None):
        packet = {"type": kind}
        if payload is not None:
            packet["payload"] = payload
        await asyncio.wait_for(self.socket.send(json.dumps(packet)), timeout=0.5)

    async def open(self, config, seat):
        from websockets.asyncio.client import connect

        check_schema(config, self.plugin.config_schema)
        check_schema(seat, self.plugin.seat_schema)
        self.kind = ("LIGHT", "HEAVY").index(seat["tank"])
        self.team = seat["team"].upper()
        self.paired = bool(seat.get("leader"))
        if seat.get("leader") == seat["id"]:
            raise ValueError("Seat cannot follow itself")
        self.costs, self.gaps, self.warnings = [], 0, 0
        query = urlencode({"playerType": "hackathonBot", "teamName": self.team, "tankType": self.kind})
        url = f"ws://{config['host']}:{config['port']}/?{query}"
        self.socket = await connect(url, proxy=None, ping_interval=None, open_timeout=5, close_timeout=0.5)
        packet = json.loads(await asyncio.wait_for(self.socket.recv(), 5))
        if packet["type"] != ACCEPTED:
            reason = packet.get("payload", {}).get("reason", "Unexpected handshake")
            raise ConnectionError(f"StereoTanks rejected player ({reason})")
        await self.send(REQUEST_STATUS)
        return self.plugin.meta["provides"]

    async def close(self):
        if self.socket is not None:
            await self.socket.close()

    async def interrupt(self, request):
        # No server-side GoTo orders: each already transmitted input lasts one tick.
        self.plan = None

    async def submit(self, command):
        action = command["action"]
        if action == HOLD:
            self.plan = None
            return self.result(evidence={"input": "pass", "tick": self.last_tick})
        if action in (FOLLOW, RALLY):
            if not self.paired or command["args"].get("target", "p2") != "p2":
                return self.result("FAILED", "TARGET_UNAVAILABLE")
        self.plan = action
        self.start_by = self.times[command["based_on_seq"]] + command["start_within_ms"] / 1000
        self.started = False
        self.stable = []
        return None

    def decide(self, frame):
        if not self.active or not self.plan:
            return NO_INPUT, None
        now = time.monotonic()
        if now >= min(self.lease, self.deadline):
            return NO_INPUT, None  # SDK lease watcher releases this task.
        if not self.started and now >= self.start_by:
            return NO_INPUT, self.result("FAILED", "EXPIRED")
        self.started = True
        if self.plan == GUARD:
            return frame.guard(), None
        if frame.me is None or frame.ally is None:
            return NO_INPUT, self.result("FAILED", "SELF_UNAVAILABLE" if frame.me is None else "TARGET_LOST")
        if not frame.close or frame.tick != self.last_tick + 1:
            self.stable.clear()
        if frame.close and self.plan == RALLY:
            self.stable.append(self.obs + 1)
            if len(self.stable) == 2:
                return NO_INPUT, self.result(evidence={"obs_seq": self.stable, "in_range": True,
                                                       "distance": frame.gap, "tick": frame.tick})
        return frame.pursue(), None

    async def respond(self, data, started):
        tick = data["tick"]
        if self.last_tick is not None:
            if tick <= self.last_tick:
                return [{"type": "event", "reason": "DUPLICATE_TICK", "tick": tick}]
            self.gaps += tick - self.last_tick - 1
        frame = Frame(data, self.team, self.kind, self.paired)
        view = frame.view()
        # Capture the plan and write under the SDK's interrupt lock. A released
        # response therefore can't overtake an in-flight command in the socket.
        async with self.lock:
            (kind, args), result = self.decide(frame)
            command_id = self.active
            payload = {"gameStateId": data["id"], **args}
            cost = round((time.perf_counter() - started) * 1000, 3)
            await self.send(kind, payload)
            self.costs.append(cost)
            self.last_tick = tick
            if result:
                self.plan = None
        view["stereotanks.grid@1"].update(score=scores(data), callback_ms=cost, skipped_ticks=self.gaps,
                                         input={"action": NAMES[kind], "command_id": command_id, **args})
        messages = [self.observe(view, tick)]
        if result:
            messages.append(result)
        return messages

    def lobby(self, data):
        own = next(t for t in data["teams"] if t["name"] == self.team)
        if not any(p["id"] == data["playerId"] and p["tankType"] == self.kind for p in own["players"]):
            raise ValueError("SEAT_MISMATCH")
        roster = {t["name"]: sorted(p["tankType"] for p in t["players"]) for t in data["teams"]}
        if roster != self.roster:
            self.roster = roster
            settings = data["serverSettings"]
            return {"type": "event", "reason": "LOBBY", "roster": roster,
                    "server": {k: settings.get(k) for k in ("version", "seed", "ticks", "broadcastInterval")}}

    def stats(self):
        ordered = sorted(self.costs)
        n = len(ordered)
        return {
            "type": "event", "reason": "CALLBACK_STATS", "samples": n, "skipped_ticks": self.gaps,
            "warnings": self.warnings,
            "callback_ms": {f"p{p}": ordered[math.ceil(n*p/100)-1] for p in (50, 95, 99, 100) if n},
        }

    async def events(self):
        try:
            async for raw in self.socket:
                started = time.perf_counter()
                msg = json.loads(raw)
                kind, data = msg["type"], msg.get("payload")
                if kind == PING:
                    await self.send(PONG)
                elif kind in (STARTING, IN_PROGRESS):
                    if not self.roster:
                        await self.send(REQUEST_LOBBY)
                    await self.send(READY)
                elif kind == LOBBY:
                    if info := self.lobby(data):
                        yield info
                elif kind == STATE:
                    for event in await self.respond(data, started):
                        if event["type"] != "result" or self.active == event["command_id"]:
                            yield event
                elif kind == FINISHED:
                    if self.active:
                        yield self.result("CANCELLED", "MATCH_ENDED")
                    yield self.stats()
                    yield self.ended(score=scores(data), reason="complete")
                    return
                elif kind & 0xF0 in (0xE0, 0xF0):
                    self.warnings += 1
                    yield {"type": "event", "reason": "SERVER_WARNING", "code": kind, "tick": self.last_tick}
        except Exception as exc:
            yield {"type": "event", "reason": "STREAM_ERROR", "detail": type(exc).__name__}
        if self.active:
            yield self.result("UNKNOWN", "DISCONNECTED")
        yield self.stats()
        yield self.ended(reason="DISCONNECTED")


if __name__ == "__main__":
    try:
        run_game(Player())
    except ModuleNotFoundError:
        write({"type": "error", "reason": "Install games/stereotanks/requirements.txt into the Host interpreter"})
    except Exception as exc:
        write({"type": "error", "reason": f"{type(exc).__name__}: {exc}"})
