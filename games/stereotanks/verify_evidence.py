"""Offline verification of recorded mixed matches. Uses only the Python standard library."""
import hashlib
import json
from pathlib import Path
import zipfile


def require(condition, message):
    if not condition:
        raise ValueError(message)


def verify(archive, record):
    def read(path):
        return archive.read(f"{record['run']}/{path}")

    data = read("native.json")
    require(hashlib.sha256(data).hexdigest() == record["replay_sha256"], "Replay digest")
    replay = json.loads(data)
    host = read("host/events.jsonl")
    summary = json.loads(read("host/summary.json"))
    require(hashlib.sha256(host).hexdigest() == summary["sha256"], "Host digest")
    events = [json.loads(line) for line in host.splitlines()]
    score = {team["name"]: team["score"] for team in replay["gameEnd"]["teams"]}
    terminal = [e["detail"]["score"] for e in events if e["type"] == "ended"]
    require(terminal == [score] * 3 and score == record["score"], "Host and server scores")
    require(json.loads(read("check.json"))["four_scores_match_replay"], "Scripted player score")

    heavy = [e for e in events if e["seat"] == "blue-heavy"]
    frames = {e["detail"]["tick"]: e["detail"]["view"] for e in heavy if e["type"] == "observation"}
    light = {r["tick"]: r["xy"] for r in map(json.loads, read("scripted-light.jsonl").splitlines())}
    players = next(t["players"] for t in replay["lobbyData"]["teams"] if t["name"] == "BLUE")
    ids = {p["tankType"]: p["id"] for p in players}
    require(len(frames) == len(light) == len(replay["gameStates"]) == 100, "Tick count")
    gaps = {}
    for state in replay["gameStates"]:
        tick = state["tick"]
        tanks = {t["ownerId"]: [t["x"], t["y"]] for t in state["map"]["tiles"]["tanks"]}
        a, b = tanks.get(ids[0]), tanks.get(ids[1])
        own = frames[tick]["stereotanks.grid@1"]["self"] or {}
        require(light[tick] == a and own.get("xy") == b, f"Position at {tick}")
        gaps[tick] = abs(a[0]-b[0]) + abs(a[1]-b[1]) if a and b else None
        require(gaps[tick] == frames[tick]["coop.squad@1"]["distance"], f"Distance at {tick}")

    command = next(e["detail"] for e in heavy if e["type"] == "command" and e["action"] == "coop.rally@1")
    result = next(e["detail"] for e in heavy if e["type"] == "result" and e["status"] == "SUCCEEDED"
                  and e["detail"]["command_id"] == command["command_id"])
    start = next(e["detail"]["tick"] for e in heavy if e["type"] == "observation"
                 and e["detail"]["obs_seq"] == command["based_on_seq"])
    end = result["evidence"]["tick"]
    require([gaps[t] for t in range(start, end+1)] == record["distance_trace_during_rally"], "Distance history")
    require(end-start == record["elapsed_ticks"] and gaps[end-1] in (1, 2) and gaps[end] in (1, 2),
            "Two stable ticks")
    if record["run"].startswith("corridor"):
        staging = json.loads(read("corridor.json"))
        p, q = light[staging["hold"]], light[staging["arrived"]]
        require(abs(p[0]-q[0])+abs(p[1]-q[1]) == 6, "Leader displacement")
        require(all(light[t] == q for t in range(staging["arrived"], end+1)), "Stationary leader")
        require(gaps[start] > 2 and end-start <= 20, "Rally threshold")
    if record["run"] == "check1":
        for tick in [*range(6, 16), *range(23, 33)]:
            submitted = frames[tick]["stereotanks.grid@1"]["input"]
            require(submitted["action"] == "pass" and submitted["command_id"] is None, f"Input at {tick}")
    print(record["run"], "verified", score, f"{gaps[start]} -> {gaps[end]} in {end-start} ticks")


if __name__ == "__main__":
    root = Path(__file__).resolve().parent / "evidence"
    index = json.loads((root / "checks.json").read_text(encoding="utf-8"))
    archive = root / "matches.zip"
    require(hashlib.sha256(archive.read_bytes()).hexdigest() == index["zip_sha256"], "Archive digest")
    with zipfile.ZipFile(archive) as z:
        for run in index["runs"]:
            verify(z, run)
