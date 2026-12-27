"""Exercise a *scripted* Human protocol connection against three Host players.

This local integration test uses a normal player stream. It never connects to
a remote host, launches the GUI or counts as manual user acceptance.
"""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path
import subprocess

from websockets.asyncio.client import connect

from openplayer.host import Room
from openplayer.plugins import dump, load
from main import (ACCEPTED, FINISHED, IN_PROGRESS, PING, PONG, READY, REQUEST_STATUS,
                  STARTING, STATE, scores)
from tactics import DIRECTION, Frame, MOVE, NO_INPUT, rotate, step, turn


def next_position(frame, heading, count, start=None):
    point = start or frame.me.pos
    for _ in range(count):
        point = step(point, heading)
        if (point in frame.blocked or not 0 <= point[0] < frame.width
                or not 0 <= point[1] < frame.height):
            return False
    return True


def scripted_move(frame, route):
    """Seek an unobstructed six-step corridor using only the leader's player view."""
    if not frame.me or frame.tick > 12 or route.get("count", 0) >= 6:
        return NO_INPUT
    if "heading" not in route:
        for index in range(len(DIRECTION)):
            if next_position(frame, index, 6):
                route["heading"] = index
                break
        else:
            return NO_INPUT
    heading = route["heading"]
    if frame.me.body != heading:
        return rotate(body=turn(frame.me.body, heading))
    if not next_position(frame, heading, 1):
        return NO_INPUT
    route["count"] = route.get("count", 0) + 1
    return MOVE, {"direction": 0}


class Corridor:
    """Stage both tanks by legal player inputs before the measured six-step run."""
    def __init__(self, room):
        self.room = room
        self.hold = self.origin = self.heading = self.arrived = self.called = None
        self.paused = set()

    async def act(self, frame):
        # Park both opponents during this positioning test. The normal mixed
        # check keeps them active throughout and measures the actual score.
        for seat in ("red-light", "red-heavy"):
            if seat not in self.paused and self.room.seats[seat].obs:
                await self.room.control(seat, "hold")
                self.paused.add(seat)
        heavy = self.room.seats["blue-heavy"]
        if self.called or not frame.me or not frame.ally:
            return NO_INPUT
        here = frame.me.pos
        if self.hold is None:
            def headings(start):
                return [h for h in range(4) if next_position(frame, h, 6, start)]

            available = headings(here)
            if not available:
                return frame.navigate(headings)
            if not frame.close or not heavy.active:
                return NO_INPUT
            if frame.me.body not in available:
                return rotate(body=turn(frame.me.body, available[0]))
            await self.room.control("blue-heavy", "hold")
            self.hold, self.heading, self.origin = frame.tick, frame.me.body, here
        if frame.tick < self.hold + 2:
            return NO_INPUT
        if abs(here[0]-self.origin[0]) + abs(here[1]-self.origin[1]) < 6:
            return (MOVE, {"direction": 0}) if next_position(frame, self.heading, 1) else NO_INPUT
        if self.arrived is None:
            self.arrived = frame.tick
        elif frame.tick > self.arrived:
            self.called = frame.tick
            await self.room.control("blue-heavy", "rally")
        return NO_INPUT


async def external_player(ws, folder, corridor):
    route = {}

    async def send(kind, payload=None):
        packet = {"type": kind}
        if payload is not None:
            packet["payload"] = payload
        await ws.send(json.dumps(packet))

    with (folder / "scripted-light.jsonl").open("x", encoding="utf-8") as log:
        async for raw in ws:
            msg = json.loads(raw)
            kind, data = msg["type"], msg.get("payload")
            if kind == PING:
                await send(PONG)
            elif kind == ACCEPTED:
                await send(REQUEST_STATUS)
            elif kind in (STARTING, IN_PROGRESS):
                await send(READY)
            elif kind == STATE:
                frame = Frame(data, "BLUE", 0, False)
                action, payload = await corridor.act(frame) if corridor else scripted_move(frame, route)
                await send(action, {"gameStateId": data["id"], **payload})
                log.write(json.dumps(dict(tick=frame.tick, xy=frame.me.pos if frame.me else None,
                                          action=action, args=payload)) + "\n")
            elif kind == FINISHED:
                return scores(data)
    raise RuntimeError("External script did not receive a terminal score")


async def exercise(room, rally):
    heavy = room.seats["blue-heavy"]
    actions = ((2, "hold"), (10, "rally")) if rally else (
        (5, "hold"), (16, "resume"), (22, "stop"), (33, "unlock"), (34, "rally"))
    for tick, action in actions:
        while (heavy.tick or 0) < tick:
            if heavy.status in {"BLOCKED", "ENDED"}:
                raise RuntimeError(f"Interrupted at {heavy.tick} with {heavy.error}")
            await asyncio.sleep(.01)
        try:
            await room.control("blue-heavy", action)
        except ValueError as exc:
            room.trace.emit("blue-heavy", "control_failure", action=action, status="FAILED", reason=str(exc))


async def play(args, folder, server):
    config = load(args.scenario)
    config["connection"] = {"host": "127.0.0.1", "port": args.port}
    room = Room(config, directory=folder / "host")
    url = f"ws://127.0.0.1:{args.port}/?playerType=Human&teamName=blue&tankType=0"
    try:
        # Wait for this server's own bind, avoiding a connection to any unrelated listener.
        for _ in range(150):
            if server.poll() is not None:
                raise RuntimeError("Server failed, inspect server.log")
            if "Map generated." in (folder / "server.log").read_text(encoding="utf-8", errors="ignore"):
                break
            await asyncio.sleep(.1)
        else:
            raise RuntimeError("Server readiness timed out")
        async with connect(url, proxy=None, ping_interval=None) as ws:
            await room.start()
            if any(s.status == "BLOCKED" for s in room.seats.values()):
                raise RuntimeError("Host failed to start a seat")
            if args.corridor:
                corridor = Corridor(room)
                final = await external_player(ws, folder, corridor)
                dump(folder / "corridor.json", {"hold": corridor.hold, "arrived": corridor.arrived,
                                                 "called": corridor.called})
            else:
                final, _ = await asyncio.gather(external_player(ws, folder, None), exercise(room, args.rally))
            for _ in range(100):
                if all(s.external or s.status == "ENDED" for s in room.seats.values()):
                    break
                await asyncio.sleep(.05)
            return [final] + [s.score for s in room.seats.values() if not s.external]
    finally:
        if room.running:
            await room.close()


def verify_positions(data, light, frames):
    """Offline only. Cross-check every observed player position against the official replay."""
    ids = {p["tankType"]: p["id"] for team in data["lobbyData"]["teams"]
           if team["name"] == "BLUE" for p in team["players"]}
    matched = 0
    for state in data["gameStates"]:
        tick = state["tick"]
        if tick not in frames or tick > len(light):
            continue
        expected = {t["ownerId"]: [t["x"], t["y"]] for t in state["map"]["tiles"]["tanks"]}
        heavy = frames[tick]["stereotanks.grid@1"]["self"] or {}
        if light[tick-1] == expected.get(ids[0]) and heavy.get("xy") == expected.get(ids[1]):
            matched += 1
    return matched


def report(folder, scorecards, rally):
    native = folder / "native.json"
    data = load(native)
    score = scores(data["gameEnd"])
    events = [json.loads(row) for row in (folder / "host/events.jsonl").read_text(encoding="utf-8").splitlines()]
    events = [e for e in events if e["seat"] == "blue-heavy"]
    frames = {e["detail"]["tick"]: e["detail"]["view"] for e in events if e["type"] == "observation"}
    inputs = {t: v["stereotanks.grid@1"]["input"] for t, v in frames.items()}
    distances = {t: v["coop.squad@1"]["distance"] for t, v in frames.items()}
    light = [json.loads(row)["xy"] for row in (folder / "scripted-light.jsonl").read_text().splitlines()]
    neutral = list(range(3, 10)) if rally else list(range(6, 16)) + list(range(23, 33))
    def at_command(action):
        anchor = next((e["detail"]["based_on_seq"] for e in events
                       if e["type"] == "command" and e["action"] == action), None)
        return next((e["detail"]["tick"] for e in events
                     if e["type"] == "observation" and e["detail"]["obs_seq"] == anchor), None)
    issued = at_command("coop.rally@1")
    reached = next((e["detail"]["evidence"]["tick"] for e in events if e["type"] == "result"
                    and e["action"] == "coop.rally@1" and e["status"] == "SUCCEEDED"), None)
    start, stop = 1, 10
    if (folder / "corridor.json").exists():
        stage = load(folder / "corridor.json")
        start, stop = stage["hold"], stage["arrived"]
        neutral = list(range(start+1, issued)) if start and issued else []
    moved = None
    if start and stop and light[start-1] and light[stop-1]:
        a,b = light[start-1], light[stop-1]
        moved = abs(a[0]-b[0]) + abs(a[1]-b[1])
    duration = reached - issued if reached and issued else None
    success = bool(duration and duration <= 20 and moved == 6 and (distances[issued] or 0) > 2
                   and distances[reached-1] in (1, 2) and distances[reached] in (1, 2)
                   and all(light[i-1] == light[stop-1] for i in range(stop, reached+1)))
    evidence = {
        "mode": "Scripted Human protocol slot, no interactive GUI or person",
        "ticks_with_both_positions_confirmed": verify_positions(data, light, frames),
        "seed": data["lobbyData"]["serverSettings"]["seed"],
        "rally_trial": rally, "leader_moved": moved, "rally_sent_tick": issued,
        "rally_initial_distance": distances.get(issued), "rally_stable_tick": reached,
        "elapsed_ticks": duration, "six_step_rally_verified": success,
        "score": score, "four_scores_match_replay": scorecards == [score] * 4,
        "replay_sha256": hashlib.sha256(native.read_bytes()).hexdigest(),
        "ticks": len(frames), "leader_start": start, "leader_stop": stop,
        "leader_segment": light[start-1:stop] if start and stop else [],
        "blue_heavy_distance_first_60": list(distances.values())[:60],
        "follow_proposals": sum(e["type"] == "proposal" and e["action"] == "coop.follow@1" for e in events),
        "neutral_ticks": neutral,
        "nonneutral_in_suspension": [t for t in neutral if inputs[t]["action"] != "pass"],
        "rally": [e["detail"]["evidence"] for e in events if e["type"] == "result"
                  and e["action"] == "coop.rally@1" and e["status"] == "SUCCEEDED"],
        "failures": [e["reason"] for e in events if e["status"] in {"FAILED", "UNKNOWN", "REJECTED"}],
    }
    dump(folder / "check.json", evidence)
    print(json.dumps(evidence, indent=2))
    if not (evidence["four_scores_match_replay"] and evidence["follow_proposals"]
            and evidence["ticks_with_both_positions_confirmed"] == 100
            and not evidence["nonneutral_in_suspension"] and evidence["rally"]
            and (success or not rally)):
        raise SystemExit("Mixed test incomplete, inspect check.json and host/events.jsonl")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, required=True, help="official game directory")
    parser.add_argument("--out", type=Path, required=True, help="new evidence directory")
    parser.add_argument("--port", type=int, default=15065)
    parser.add_argument("--seed", type=int, default=130)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--rally", action="store_true", help="probe the spawn area without repositioning")
    mode.add_argument("--corridor", action="store_true", help="stage a clear corridor, then measure the rally")
    parser.add_argument("--scenario", type=Path, default=Path("scenarios/tanks-human.json"))
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("Invalid port")
    folder, home = args.out.resolve(), args.home.resolve()
    folder.mkdir(parents=True, exist_ok=False)
    command = [str(home / "GameServer.exe"), "-h", "127.0.0.1", "-p", str(args.port),
               "-n", "4", "-b", "100", "-s", str(args.seed), "-t", "100",
               "-r", "--replay-filepath", str(folder / "native.json")]
    with (folder / "server.log").open("x") as log:
        server = subprocess.Popen(command, cwd=home, stdout=log, stderr=subprocess.STDOUT,
                                  creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            cards = asyncio.run(asyncio.wait_for(play(args, folder, server), 60))
            server.wait(timeout=10)
        finally:
            if server.poll() is None:
                server.terminate()
                server.wait()
    report(folder, cards, args.rally or args.corridor)


if __name__ == "__main__":
    main()
