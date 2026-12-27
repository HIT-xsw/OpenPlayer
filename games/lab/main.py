"""Deterministic offline exercise, not a replacement for any live game."""

import asyncio
from openplayer.sdk import GameSession, run_game


class Corridor(GameSession):
    async def open(self, config, seat):
        self.x, self.target, self.action = 0, 7, None
        self.stable = 0
        return ["coop.squad@1"]

    async def submit(self, m):
        self.action = m["action"]
        self.stable = 0
        if self.action == "coop.hold@1":
            return self.result()

    async def interrupt(self, m):
        self.action = None

    async def events(self):
        for tick in range(36000):
            if (
                self.active
                and self.action in ("coop.rally@1", "coop.follow@1")
                and abs(self.x - self.target) > 1
            ):
                self.x += 1 if self.target > self.x else -1
            close = abs(self.x - self.target) <= 1
            self.stable = (self.stable + 1) if close else 0
            yield self.observe(
                {
                    "coop.squad@1": {
                        "leader_ref": "p2",
                        "contact": "visible",
                        "in_range": close,
                    },
                    "corridor": {"x": self.x, "destination": self.target},
                },
                tick,
            )
            if self.active and self.action == "coop.rally@1" and self.stable >= 2:
                yield self.result(
                    evidence={"x": self.x, "distance": abs(self.x - self.target)}
                )
            await asyncio.sleep(0.1)


if __name__ == "__main__":
    run_game(Corridor())
