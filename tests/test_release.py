"""Check recorded files exactly as downstream Git checkouts receive them."""
import json
import tempfile
import unittest
from pathlib import Path

from openplayer.plugins import ROOT
from openplayer.trace import Replay
from tools.export_demo import export


class ReleaseTests(unittest.TestCase):
    def test_replay_integrity(self):
        for name in ("minecraft", "tanks"):
            with self.subTest(game=name):
                path = ROOT / "examples" / "replays" / name
                replay = Replay(path)
                lock = json.loads((path / "manifest.lock.json").read_bytes())
                self.assertEqual(replay.state()["match_id"], lock["match_id"])
                replay.playback(replay.duration // 2, False)
                self.assertTrue(any(s["view"] for s in replay.state()["seats"]))

    def test_standalone_viewer(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "demo.html"
            export(dest)
            html = dest.read_text(encoding="utf-8")
            self.assertNotIn("/*RECORDINGS*/", html)
            self.assertIn("org.openplayer.minecraft-java", html)
            self.assertIn("org.openplayer.stereotanks", html)
