"""A single player's state projection and one-tick, side-effect-free controls."""
from collections import deque
from dataclasses import dataclass

# StereoTanks wire values. Axes are x to the right and y down, starting at zero.
DIRECTION = ((0, -1), (1, 0), (0, 1), (-1, 0))
MOVE, TURN, USE, CAPTURE, PASS = 0x49, 0x4A, 0x4B, 0x4C, 0x4F
NO_INPUT = PASS, {}
NAMES = {MOVE: "move", TURN: "turn", USE: "fire", CAPTURE: "capture", PASS: "pass"}


def distance(a, b):
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


def step(pos, heading):
    dx, dy = DIRECTION[heading]
    return pos[0] + dx, pos[1] + dy


@dataclass(frozen=True)
class Tank:
    pos: tuple
    body: int
    turret: int
    ammo: int | None
    health: int | None
    kind: int

    @classmethod
    def parse(cls, pos, item):
        turret = item["turret"]
        return cls(pos, item["direction"], turret["direction"], turret.get("bulletCount"),
                   item.get("health"), item["type"])

    def project(self):
        return {"xy": self.pos, "body": self.body, "turret": self.turret,
                "ammo": self.ammo, "hp": self.health, "tank": self.kind}


def turn(current, desired):
    if current == desired:
        return None
    return 0 if (desired - current) % 4 == 3 else 1


def rotate(body=None, turret=None):
    return TURN, {"tankRotation": body, "turretRotation": turret}


class Frame:
    """All locations come from the current player packet. No spectator data or map guesses."""
    def __init__(self, data, team, kind, paired):
        self.tick = data["tick"]
        players = next(t["players"] for t in data["teams"] if t["name"] == team)
        self.me = self.ally = None
        self.paired = paired
        my_id = data["playerId"]
        if my_id not in {p["id"] for p in players} or len(players) > 2:
            raise ValueError("TEAM_MISMATCH")
        others = [p["id"] for p in players if p["id"] != my_id]
        self.walls, self.blocked, self.enemies, self.hazards = set(), set(), [], []
        self.zones = data["map"]["zones"]
        tiles = data["map"]["tiles"]
        self.width, self.height = len(tiles), len(tiles[0])
        for x, column in enumerate(tiles):
            for y, cell in enumerate(column):
                for item in cell:
                    name, obj = item["type"].lower(), item.get("payload", {})
                    pos = x, y
                    if name == "wall":
                        self.walls.add(pos)
                        self.blocked.add(pos)
                    elif name == "tank":
                        tank = Tank.parse(pos, obj)
                        if obj["ownerId"] == my_id:
                            if tank.kind != kind:
                                raise ValueError("TANK_MISMATCH")
                            self.me = tank
                        elif obj["ownerId"] in others:
                            self.ally = tank
                            self.blocked.add(pos)
                        else:
                            self.enemies.append(tank)
                            self.blocked.add(pos)
                    elif name in ("bullet", "mine", "laser"):
                        self.hazards.append({"type": name, "xy": pos,
                                             "direction": obj.get("direction", obj.get("orientation"))})
                        if name == "mine":
                            self.blocked.add(pos)
        self.gap = distance(self.me.pos, self.ally.pos) if self.me and self.ally else None
        self.close = self.gap in (1, 2)
        self.contact = "unavailable" if not paired or not self.me else "visible" if self.ally else "lost"

    def view(self):
        return {
            "coop.squad@1": {
                "leader_ref": "p2" if self.paired else None,
                "contact": self.contact, "in_range": self.close if self.paired else False,
                "distance": self.gap if self.paired else None,
            },
            "stereotanks.grid@1": {
                "size": [self.width, self.height],
                "self": self.me.project() if self.me else None,
                "ally": self.ally.project() if self.ally else None,
                "enemies": [t.project() for t in self.enemies],
                "walls": sorted(self.walls), "shots": self.hazards, "zones": self.zones,
            },
        }

    def navigate(self, goal):
        """Breadth-first search to any legal target tile. Prefer straight or reverse."""
        me = self.me
        if not me or goal(me.pos):
            return NO_INPUT
        paths, seen = deque([(me.pos, None)]), {me.pos}
        while paths:
            start, first = paths.popleft()
            for delta in (0, 2, 1, -1):
                heading = (me.body + delta) % 4
                pos = step(start, heading)
                if pos in self.blocked or pos in seen:
                    continue
                if not (0 <= pos[0] < self.width and 0 <= pos[1] < self.height):
                    continue
                chosen = heading if first is None else first
                if goal(pos):
                    if chosen == me.body:
                        return MOVE, {"direction": 0}
                    if (chosen - me.body) % 4 == 2:
                        return MOVE, {"direction": 1}
                    return rotate(body=turn(me.body, chosen))
                seen.add(pos)
                paths.append((pos, chosen))
        return NO_INPUT

    def pursue(self):
        if not (self.me and self.ally and self.paired):
            return NO_INPUT
        return self.navigate(lambda p: distance(p, self.ally.pos) in (1, 2))

    def guard(self):
        """Engage only the first visible tank on a clear ray. Otherwise occupy a zone."""
        if not self.me:
            return NO_INPUT
        if self.me.ammo and self.me.ammo > 0:
            targets = {t.pos for t in self.enemies}
            for delta in (0, 1, -1, 2):
                heading = (self.me.turret + delta) % 4
                cursor = self.me.pos
                for _ in range(max(self.width, self.height)):
                    cursor = step(cursor, heading)
                    if cursor in targets:
                        if delta:
                            return rotate(turret=turn(self.me.turret, heading))
                        return USE, {"abilityType": 0}
                    if cursor in self.blocked:
                        break

        def inside(point):
            x, y = point
            return any(z["x"] <= x < z["x"] + z["width"] and
                       z["y"] <= y < z["y"] + z["height"] for z in self.zones)

        if inside(self.me.pos):
            return CAPTURE, {}
        return self.navigate(inside) if self.zones else NO_INPUT
