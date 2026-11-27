"""Session overrides: what the launcher forces into the session .rdp (stdlib unittest, headless)."""

import importlib.util
import os
import stat
import tempfile
import unittest
from itertools import product
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

SCRIPT = Path(__file__).resolve().parent.parent / "rdp-launcher.py"
spec = importlib.util.spec_from_file_location("rdp_launcher", SCRIPT)
launcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(launcher)


def checkbox(checked: bool):
    return SimpleNamespace(isChecked=lambda: checked)


def overrides_for(fullscreen: bool, clipboard: bool, drives: bool, media: bool) -> dict[str, str]:
    """Run the real override logic without building the dialog (no QSettings, no display)."""
    fake = SimpleNamespace(fullscreen_chk=checkbox(fullscreen), clipboard_chk=checkbox(clipboard),
                           drives_chk=checkbox(drives), media_chk=checkbox(media))
    return launcher.RdpLauncher._session_overrides(fake)


class SessionOverridesTest(unittest.TestCase):
    def test_forced_keys_present_for_every_checkbox_state(self):
        for states in product([False, True], repeat=4):
            with self.subTest(states=states):
                overrides = overrides_for(*states)
                self.assertEqual(overrides["autoreconnection enabled"], "i:1")
                self.assertEqual(overrides["autoreconnect max retries"], "i:5")
                self.assertEqual(overrides["authentication level"], "i:2")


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
            "autoreconnection enabled:i:0\n"
            "authentication level:i:0\n"
            "autoreconnect max retries:i:20\n",
            encoding="utf-8")
        self.session = launcher.write_session_rdp(self.source, overrides_for(True, True, True, True))

    def test_conflicting_source_lines_are_dropped(self):
        lines = self.session.read_text(encoding="utf-8").splitlines()
        self.assertEqual([l for l in lines if l.startswith("autoreconnection enabled")],
                         ["autoreconnection enabled:i:1"])
        self.assertEqual([l for l in lines if l.startswith("autoreconnect max retries")],
                         ["autoreconnect max retries:i:5"])
        self.assertEqual([l for l in lines if l.startswith("authentication level")],
                         ["authentication level:i:2"])
        self.assertIn("full address:s:host.invalid", lines)

    def test_session_file_mode_is_0600(self):
        self.assertEqual(stat.S_IMODE(self.session.stat().st_mode), 0o600)

    def test_session_file_lives_in_runtime_dir(self):
        self.assertEqual(self.session.parent, self.tmp)


if __name__ == "__main__":
    unittest.main()
