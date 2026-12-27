"""Offline CLI for extension authors. Nothing here is required for a game session."""

import asyncio
from pathlib import Path
import shutil
import tempfile
from .host import Room
from .plugins import ROOT, ID, dump, discover, load, loads, negotiate, check_schema
from .process import Child


def create(a):
    if not ID.fullmatch(a.name):
        raise ValueError("expected an id like me.my_plugin")
    if a.template == "node" and a.kind != "agent":
        raise ValueError(
            "Node starter is an Agent. See games/minecraft-java for a game bridge."
        )
    turn = a.template == "python-turn"
    if a.kind == "game":
        src = ROOT / "games" / ("cards" if turn else "lab")
    else:
        src = ROOT / "agents" / ("cards" if turn else "squadmate")
    path = (a.dest or Path(a.name)).resolve()
    meta = load(src / "plugin.json")
    meta["id"] = a.name
    path.mkdir(parents=True, exist_ok=False)
    if a.template == "node":
        meta["entry"] = ["node", "main.js"]
        shutil.copyfile(ROOT / "templates/node-agent.js", path / "main.js")
    else:
        shutil.copyfile(src / "main.py", path / "main.py")
    if (src / "fixtures").is_dir():
        shutil.copytree(src / "fixtures", path / "fixtures")
    if a.kind == "game":
        config = load(ROOT / "scenarios" / ("cards.json" if turn else "demo.json"))
        config["game"] = a.name
        dump(path / "scenario.json", config)
    dump(path / "plugin.json", meta)
    return path


async def probe(p, fixture):
    if p.kind == "game":
        path = p.path / "scenario.json"
        if fixture:
            path = Path(fixture)
        elif not path.exists():
            path = (
                ROOT
                / "scenarios"
                / ("cards.json" if p.meta["clock"] == "turn" else "demo.json")
            )
            if load(path)["game"] != p.id:
                raise ValueError("supply --fixture path/to/your-offline-scenario.json")
        cfg = load(path)
        if cfg["game"] != p.id:
            raise ValueError("scenario game id mismatch")
        with tempfile.TemporaryDirectory() as d:
            r = Room(cfg, Path(d) / "trace")
            try:
                async with asyncio.timeout(15):
                    await r.start()
                    while True:
                        if bad := next(
                            (s for s in r.seats.values() if s.status == "BLOCKED"), None
                        ):
                            raise ValueError(bad.error)
                        if all(
                            s.status in ("ENDED", "EXTERNAL") for s in r.seats.values()
                        ):
                            break
                        if p.meta["clock"] != "turn" and r.trace.counts["ack"] > 0:
                            break
                        await asyncio.sleep(0.04)
                    if not r.trace.counts["ack"] or any(
                        s.counts["rejected"] for s in r.seats.values()
                    ):
                        raise ValueError("no accepted command or invalid intents")
                    return {
                        "game": p.id,
                        "acks": r.trace.counts["ack"],
                        "scores": [s.score for s in r.seats.values()],
                    }
            finally:
                if r.running:
                    await r.close()
    if not fixture:
        raise ValueError(
            "--fixture minecraft/rally, stereotanks/rally or a JSONL path required"
        )
    path = Path(fixture)
    if not path.is_file():
        path = ROOT / "fixtures" / (fixture + ".jsonl")
    frames = [
        loads(line)
        for line in path.read_text(encoding="utf-8-sig").splitlines()
        if line.strip()
    ]
    if not frames:
        raise ValueError("empty fixture")
    game = discover()[frames[0]["game"]]
    caps, actions = negotiate(game, p, frames[0].get("provides"))
    driver = Child(p)
    await driver.start()
    ids = {"epoch": 1, "session_id": "offline"}
    output = []
    try:
        async with asyncio.timeout(10):
            await driver.send(
                "init",
                protocol="1.0",
                seat={"id": "test"},
                actions=actions,
                provides=caps,
                config=frames[0].get("agent_config", {}),
                **ids,
            )
            if (await driver.read())["type"] != "ready":
                raise ValueError("bad handshake")
            for n, frame in enumerate(frames, 1):
                ref = {**ids, "window_id": str(n), "control_rev": 0}
                await driver.send(
                    "decision_request",
                    **ref,
                    obs_seq=n,
                    view=frame["view"],
                    allowed=list(actions),
                    choices=frame.get("choices"),
                    active=None,
                    budget_ms=1000,
                )
                reply = await asyncio.wait_for(driver.read(), 1)
                if reply.get("type") != "proposal" or any(
                    reply.get(k) != v for k, v in {**ref, "based_on_seq": n}.items()
                ):
                    raise ValueError("uncorrelated proposal")
                if not reply.get("abstain"):
                    act = reply.get("action")
                    if act not in actions:
                        raise ValueError(f"unexpected action {act}")
                    check_schema(reply.get("args", {}), actions[act].get("parameters"))
                output.append(
                    {
                        k: reply.get(k)
                        for k in ("action", "args", "abstain", "reason")
                        if k in reply
                    }
                )
        return {"agent": p.id, "game": game.id, "proposals": output}
    finally:
        await driver.close()
