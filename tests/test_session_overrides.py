"""Session overrides: what the launcher forces into the session .rdp (stdlib unittest, headless)."""

import os
import stat
import tempfile
import unittest
from itertools import product
from pathlib import Path

from support import launcher


class SessionOverridesTest(unittest.TestCase):
    def test_forced_keys_present_for_every_checkbox_state(self):
        names = ("fullscreen", "clipboard", "drives", "media", "multimon", "dynamic")
        for states in product([False, True], repeat=len(names)):
            with self.subTest(states=states):
                kwargs = dict(zip(names, states))
                overrides = launcher.session_overrides(**kwargs)
                # FreeRDP auto-reconnect is off: the launcher reconnects through the broker (ADR-0009)
                self.assertEqual(overrides["autoreconnection enabled"], "i:0")
                self.assertEqual(overrides["authentication level"], "i:2")
                self.assertEqual(overrides["use multimon"], f"i:{int(kwargs['multimon'])}")
                self.assertEqual(overrides["dynamic resolution"], f"i:{int(kwargs['dynamic'])}")


class SessionRdpTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        saved = os.environ.get("XDG_RUNTIME_DIR")
        os.environ["XDG_RUNTIME_DIR"] = str(self.tmp)
        self.addCleanup(lambda: os.environ.__setitem__("XDG_RUNTIME_DIR", saved)
                        if saved is not None else os.environ.pop("XDG_RUNTIME_DIR", None))
        self.source = self.tmp / "source.rdp"
        self.source.write_text(
            "full address:s:host.invalid\n"
            "autoreconnection enabled:i:1\n"
            "authentication level:i:0\n"
            "autoreconnect max retries:i:20\n"
            " AutoReconnection Enabled :i:1\n"
            "use multimon:i:0\n"
            "dynamic resolution:i:0\n",
            encoding="utf-8")
        self.session = launcher.write_session_rdp(self.source, launcher.session_overrides(
            fullscreen=True, clipboard=True, drives=True, media=True, multimon=True, dynamic=True))

    def test_conflicting_source_lines_are_dropped(self):
        lines = self.session.read_text(encoding="utf-8").splitlines()

        def with_key(key: str) -> list[str]:
            return [l for l in lines if l.split(":", 1)[0].strip().lower() == key]

        self.assertEqual(with_key("autoreconnection enabled"), ["autoreconnection enabled:i:0"])
        self.assertEqual(with_key("authentication level"), ["authentication level:i:2"])
        self.assertEqual(with_key("use multimon"), ["use multimon:i:1"])
        self.assertEqual(with_key("dynamic resolution"), ["dynamic resolution:i:1"])
        self.assertIn("full address:s:host.invalid", lines)
        # Not an override any more: the source value passes through (moot with auto-reconnect off)
        self.assertEqual(with_key("autoreconnect max retries"), ["autoreconnect max retries:i:20"])

    def test_session_file_mode_is_0600(self):
        self.assertEqual(stat.S_IMODE(self.session.stat().st_mode), 0o600)

    def test_session_file_lives_in_runtime_dir(self):
        self.assertEqual(self.session.parent, self.tmp)


if __name__ == "__main__":
    unittest.main()
