"""Three seats, one authoritative SQLite table, private observations, atomic turns."""

import asyncio
import os
import sqlite3
import tempfile
from pathlib import Path
from openplayer.sdk import GameSession, run_game


class Table(GameSession):
    async def open(self, config, seat):
        self.retry = False
        self.index = seat["index"]
        if self.index not in range(3):
            raise ValueError("index must be 0..2")
        self.db = sqlite3.connect(
            Path(os.environ.get("OPENPLAYER_TEMP", tempfile.gettempdir()))
            / ("op-cards-" + self.match_id + ".sqlite"),
            timeout=2,
        )
        with self.db:
            self.db.execute(
                "CREATE TABLE IF NOT EXISTS plays(turn INTEGER PRIMARY KEY, seat INTEGER, card INTEGER UNIQUE)"
            )
        return ["cards.turn@1"]

    async def submit(self, m):
        card = m["args"]["card"]
        turn = int(m["window_id"])
        with self.db:
            cur = self.db.execute(
                """INSERT OR IGNORE INTO plays SELECT ?,?,?
                WHERE (SELECT COUNT(*) FROM plays)=? AND ?%3=? AND (? - 1)%3=?""",
                (turn, self.index, card, turn, turn, self.index, card, self.index),
            )
        if not cur.rowcount:
            self.retry = True
            return self.result("FAILED", "ILLEGAL_OR_CLOSED")
        return self.result(evidence={"turn": turn, "played": card})

    async def events(self):
        last = -1
        while True:
            rows = self.db.execute(
                "SELECT seat,card FROM plays ORDER BY turn"
            ).fetchall()
            t = len(rows)
            if t != last or self.retry:
                self.retry = False
                last = t
                hand = sorted(set(range(1 + self.index, 10, 3)) - {c for _, c in rows})
                yield self.observe(
                    {
                        "cards.turn@1": {
                            "actor": t % 3,
                            "me": self.index,
                            "hand": hand,
                            "played": [v for _, v in rows],
                        }
                    },
                    t,
                )
                if t == 9:
                    yield self.ended(sum(c for s, c in rows if s == self.index))
                    return
                if t % 3 == self.index:
                    yield self.window(t, hand)
            await asyncio.sleep(0.03)

    async def close(self):
        if hasattr(self, "db"):
            self.db.close()


if __name__ == "__main__":
    run_game(Table())
