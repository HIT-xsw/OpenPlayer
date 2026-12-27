"""Prove registration from a separate working directory and a clean registry."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from openplayer.plugins import ROOT


class ExtensionTests(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.root = Path(home.name)
        self.env = {
            **os.environ,
            "OPENPLAYER_HOME": str(self.root / "registry"),
            "PYTHONPATH": str(ROOT),
            "PYTHONUTF8": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
        }

    def cli(self, *args, code=0):
        p = subprocess.run(
            [sys.executable, "-m", "openplayer", *args],
            cwd=self.root,
            env=self.env,
            capture_output=True,
            timeout=35,
            encoding="utf8",
        )
        self.assertEqual(p.returncode, code, p.stdout + p.stderr)
        return p.stdout if not code else p.stderr

    def test_game_outside_repo(self):
        self.cli("init", "game", "local.cards", "--template", "python-turn")
        self.cli("validate", "local.cards")
        self.cli("plugin", "add", "local.cards")
        result = json.loads(
            self.cli("test", "game", "local.cards", "--driver", "scripted")
        )
        self.assertEqual(result["acks"], 9)
        self.assertEqual(result["scores"], [12, 15, 18])
        self.assertIn(
            "INCOMPATIBLE",
            self.cli(
                "check",
                "--game",
                "local.cards",
                "--agent",
                "org.openplayer.squadmate",
                code=2,
            ),
        )
        self.cli("plugin", "remove", "local.cards")
        self.assertTrue((self.root / "local.cards/main.py").is_file())

    @unittest.skipUnless(shutil.which("node"), "Node.js not installed")
    def test_cross_language_agent(self):
        self.cli("init", "agent", "local.buddy", "--template", "node")
        self.cli("plugin", "add", "local.buddy")
        for name in ["minecraft", "stereotanks"]:
            reply = json.loads(
                self.cli("test", "agent", "local.buddy", "--fixture", name + "/rally")
            )
            self.assertEqual(
                reply["proposals"],
                [{"action": "coop.follow@1", "args": {"target": "p2"}}],
            )
        self.cli("plugin", "remove", "local.buddy")
