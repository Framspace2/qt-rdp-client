"""Account key and Password store: secret-tool and sdl-freerdp3 faked on PATH (stdlib unittest, headless)."""

import importlib.util
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# The dialog writes QSettings and a session .rdp: keep both away from the real
# config and runtime dirs even outside check.sh
_config = tempfile.TemporaryDirectory()
os.environ["XDG_CONFIG_HOME"] = _config.name
_runtime = tempfile.TemporaryDirectory()
os.chmod(_runtime.name, 0o700)
os.environ["XDG_RUNTIME_DIR"] = _runtime.name

SCRIPT = Path(__file__).resolve().parent.parent / "rdp-launcher.py"
spec = importlib.util.spec_from_file_location("rdp_launcher", SCRIPT)
launcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(launcher)

PASSWORD = "S3cret pw\\x"
SAVED = "saved-Pw!"

# Records argv, environment and stdin of each call as a JSON line; behavior.json sets the
# lookup output, its delay and the exit code
FAKE_SECRET_TOOL = f"""#!{sys.executable}
import json, os, sys, time
from pathlib import Path
here = Path(__file__).resolve().parent
behavior = json.loads((here / "behavior.json").read_text())
stdin = sys.stdin.buffer.read().decode()
with open(here / "calls.jsonl", "a") as log:
    log.write(json.dumps({{"argv": sys.argv[1:], "env": dict(os.environ), "stdin": stdin}}) + "\\n")
if sys.argv[1] == "lookup":
    time.sleep(behavior.get("lookup_delay", 0))
    sys.stdout.write(behavior.get("lookup_stdout", ""))
sys.exit(behavior.get("exit", 0))
"""

# Answers --version like FreeRDP 3; otherwise records FREERDP_ARGS and exits with the code in
# freerdp_exit ("kill" ends it by a signal)
FAKE_FREERDP = f"""#!{sys.executable}
import os, signal, sys, time
from pathlib import Path
here = Path(__file__).resolve().parent
if sys.argv[1:] == ["--version"]:
    print("This is FreeRDP version 3.33.1")
    sys.exit(0)
(here / "freerdp_args").write_text(os.environ.get("FREERDP_ARGS", ""))
while (here / "freerdp_hold").exists():  # keeps the session running until the test releases it
    time.sleep(0.01)
code = (here / "freerdp_exit").read_text().strip()
if code == "kill":
    os.kill(os.getpid(), signal.SIGKILL)
sys.exit(int(code))
"""


def wait_until(condition, timeout_ms: int = 5000) -> bool:
    """Run the Qt event loop until condition() holds or the timeout expires."""
    deadline = time.monotonic() + timeout_ms / 1000
    while not condition():
        if time.monotonic() > deadline:
            return False
        launcher.QApplication.processEvents()
        time.sleep(0.005)
    return True


class AccountKeyTest(unittest.TestCase):
    def test_table(self):
        table = [
            (("DOMAIN\\User", ""), ("domain", "user")),
            (("DOMAIN\\User", "OTHER"), ("domain", "user")),
            (("User@Domain.TLD", "OTHER"), ("", "user@domain.tld")),
            (("User@Domain.TLD", ""), ("", "user@domain.tld")),
            (("First.Last", "CONTOSO"), ("contoso", "first.last")),
            (("First.Last", ""), ("", "first.last")),
            (("  First.Last ", " CONTOSO  "), ("contoso", "first.last")),
            ((" Contoso\\Me ", ""), ("contoso", "me")),
        ]
        for (user, domain), expected in table:
            with self.subTest(user=user, domain=domain):
                self.assertEqual(launcher.account_key(user, domain), expected)


class FakeToolsTest(unittest.TestCase):
    """Fake secret-tool and sdl-freerdp3 first on PATH, a headless Qt event loop."""

    def setUp(self):
        self.app = launcher.QApplication.instance() or launcher.QApplication([])
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.bin = Path(tmp.name)
        for name, body in (("secret-tool", FAKE_SECRET_TOOL), ("sdl-freerdp3", FAKE_FREERDP)):
            (self.bin / name).write_text(body)
            (self.bin / name).chmod(0o755)
        self.behave()
        (self.bin / "freerdp_exit").write_text("0")
        saved_path = os.environ["PATH"]
        os.environ["PATH"] = f"{self.bin}{os.pathsep}{saved_path}"
        self.addCleanup(os.environ.__setitem__, "PATH", saved_path)

    def behave(self, lookup_stdout: str = "", exit_code: int = 0, lookup_delay: float = 0):
        (self.bin / "behavior.json").write_text(json.dumps(
            {"lookup_stdout": lookup_stdout, "exit": exit_code, "lookup_delay": lookup_delay}))

    def calls(self) -> list[dict]:
        log = self.bin / "calls.jsonl"
        if not log.exists():
            return []
        return [json.loads(line) for line in log.read_text().splitlines()]

    def assert_password_never_on_argv_or_env(self, *passwords: str):
        for call in self.calls():
            for password in passwords:
                self.assertFalse(any(password in arg for arg in call["argv"]), call["argv"])
                self.assertFalse(any(password in k or password in v for k, v in call["env"].items()))
                self.assertNotIn("FREERDP_ARGS", call["env"])


class PasswordStoreTest(FakeToolsTest):
    KEY = ("contoso", "first.last")

    def setUp(self):
        super().setUp()
        self.logged: list[str] = []
        self.store = launcher.PasswordStore(None, self.logged.append)

    def lookup(self):
        results = []
        self.store.lookup(self.KEY, results.append)
        self.assertTrue(wait_until(lambda: results))
        return results[0]

    def settle(self):
        self.assertTrue(wait_until(lambda: not self.store.running))

    def test_lookup_returns_stdout_without_one_trailing_newline(self):
        self.behave(lookup_stdout=PASSWORD + "\n")
        self.assertEqual(self.lookup(), PASSWORD)
        self.behave(lookup_stdout=PASSWORD)
        self.assertEqual(self.lookup(), PASSWORD)
        self.assert_password_never_on_argv_or_env(PASSWORD)

    def test_lookup_failure_gives_no_password(self):
        self.behave(lookup_stdout=PASSWORD, exit_code=1)
        self.assertIsNone(self.lookup())
        self.behave(lookup_stdout="")
        self.assertIsNone(self.lookup())
        self.behave(lookup_stdout="\n")
        self.assertIsNone(self.lookup())

    def test_store_writes_password_only_on_stdin(self):
        self.store.store(self.KEY, PASSWORD)
        self.settle()
        [call] = self.calls()
        self.assertEqual(call["stdin"], PASSWORD)
        self.assertEqual(call["argv"][0], "store")
        self.assertIn("--label", call["argv"])
        self.assert_password_never_on_argv_or_env(PASSWORD)
        self.assertEqual(self.logged, [])

    def test_lookup_store_and_clear_share_attributes(self):
        self.store.lookup(self.KEY, lambda _: None)
        self.store.store(self.KEY, PASSWORD)
        self.store.clear(self.KEY)
        self.settle()
        attributes = {}
        for call in self.calls():
            argv = call["argv"]
            if argv[0] == "store":
                label = argv.index("--label")
                argv = argv[:label] + argv[label + 2:]
            attributes[argv[0]] = argv[1:]
        expected = ["application", "rdp-launcher", "domain", "contoso", "username", "first.last"]
        self.assertEqual(attributes, {"lookup": expected, "store": expected, "clear": expected})

    def test_store_failure_is_logged_without_password(self):
        self.behave(exit_code=1)
        self.store.store(self.KEY, PASSWORD)
        self.settle()
        self.assertEqual(len(self.logged), 1)
        self.assertNotIn(PASSWORD, self.logged[0])

    def test_missing_secret_tool_gives_no_password(self):
        self.store.program = str(self.bin / "missing-secret-tool")
        self.assertIsNone(self.lookup())
        self.store.store(self.KEY, PASSWORD)
        self.store.clear(self.KEY)
        self.settle()
        self.assertEqual(len(self.logged), 2)


class SavedPasswordWiringTest(FakeToolsTest):
    """The real dialog: Connect, the session outcome, and the Saved password."""

    def setUp(self):
        super().setUp()
        rdp = self.bin / "source.rdp"
        rdp.write_text("full address:s:host.invalid\n", encoding="utf-8")
        self.warnings: list[str] = []
        patcher = mock.patch.object(launcher.QMessageBox, "warning",
                                    lambda _parent, _title, text: self.warnings.append(text))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.window = launcher.RdpLauncher(str(rdp))
        self.addCleanup(self.window.deleteLater)
        self.window.user_edit.setText("CONTOSO\\First.Last")

    def connect(self, password: str, remember: bool, freerdp_exit: str = "0", typed_midway: str = ""):
        """Connect and wait for the attempt to end; typed_midway is typed into the password field
        while the fake FreeRDP session runs, before it exits."""
        (self.bin / "freerdp_exit").write_text(freerdp_exit)
        w = self.window
        w.remember_chk.setChecked(remember)
        w.pass_edit.setText(password)
        hold = self.bin / "freerdp_hold"
        if typed_midway:
            hold.write_text("")
        w._connect()
        if typed_midway:
            self.assertTrue(wait_until(lambda: w._running() and w.pass_edit.text() == ""))
            w.pass_edit.setText(typed_midway)
            hold.unlink()
        # The session's end starts store/clear synchronously: both idle means the attempt is over
        self.assertTrue(wait_until(lambda: not w.passwords.running and not w._running()))

    def ops(self) -> list[str]:
        return [call["argv"][0] for call in self.calls()]

    def freerdp_arg(self, prefix: str) -> str | None:
        args = self.bin / "freerdp_args"
        if not args.exists():
            return None
        return next((a[len(prefix):] for a in args.read_text().split("\n") if a.startswith(prefix)), None)

    def freerdp_password(self) -> str | None:
        return self.freerdp_arg("/p:")

    def test_no_wallet_call_at_construction(self):
        self.assertEqual(self.calls(), [])

    def test_saved_password_reaches_freerdp_via_args_env(self):
        self.behave(lookup_stdout=SAVED)
        self.connect("", remember=True)
        self.assertEqual(self.freerdp_password(), SAVED)
        self.assertEqual(self.ops(), ["lookup"])  # not stored again
        self.assertEqual(self.warnings, [])
        self.assertTrue(self.window.connect_btn.isEnabled())

    def test_lookup_not_found_asks_and_does_not_connect(self):
        self.behave(exit_code=1)
        self.connect("", remember=True)
        self.assertIsNone(self.freerdp_password())
        self.assertEqual(self.warnings, ["Enter the password."])
        self.assertTrue(self.window.connect_btn.isEnabled())

    def test_typed_password_stored_after_clean_exit(self):
        self.connect(PASSWORD, remember=True)
        self.assertEqual(self.freerdp_password(), PASSWORD)
        [call] = self.calls()
        self.assertEqual((call["argv"][0], call["stdin"]), ("store", PASSWORD))
        self.assert_password_never_on_argv_or_env(PASSWORD)
        self.assertIsNone(self.window.session_password)
        self.assertEqual(self.window.pass_edit.text(), "")

    def test_exit_132_keeps_and_stores(self):
        self.connect(PASSWORD, remember=True, freerdp_exit="132")
        self.assertEqual(self.ops(), ["store"])

    def test_rejected_or_expired_clears_entry_and_field(self):
        # _launch already empties the field, so the end-of-session clear only matters for
        # text typed while the session runs
        midway = "typed-midway"
        for code in ("134", "148"):
            for typed in (PASSWORD, ""):
                with self.subTest(code=code, typed=bool(typed)):
                    (self.bin / "calls.jsonl").unlink(missing_ok=True)
                    self.behave(lookup_stdout=SAVED)
                    self.connect(typed, remember=True, freerdp_exit=code, typed_midway=midway)
                    self.assertEqual(self.ops(), ["clear"] if typed else ["lookup", "clear"])
                    self.assertEqual(self.window.pass_edit.text(), "")

    def test_clean_exit_keeps_text_typed_midway(self):
        self.connect(PASSWORD, remember=True, typed_midway="typed-midway")
        self.assertEqual(self.window.pass_edit.text(), "typed-midway")

    def test_inputs_locked_during_lookup_and_session_keeps_connect_account(self):
        self.behave(lookup_stdout=SAVED, lookup_delay=0.3)
        w = self.window
        w.domain_edit.setText("CONTOSO")
        w.user_edit.setText("First.Last")
        w.remember_chk.setChecked(True)
        w._connect()
        locked = (w.user_edit, w.pass_edit, w.domain_edit, w.remember_chk, w.connect_btn)
        self.assertTrue(w.passwords.running)
        self.assertFalse(any(widget.isEnabled() for widget in locked))
        w.user_edit.setText("someone.else")  # what an edit slipping through would do
        (self.bin / "freerdp_exit").write_text("0")
        self.assertTrue(wait_until(lambda: not w.passwords.running and not w._running()))
        self.assertEqual(self.freerdp_arg("/u:"), "First.Last")
        self.assertEqual(self.freerdp_arg("/d:"), "CONTOSO")
        self.assertEqual(self.freerdp_password(), SAVED)
        self.assertTrue(all(widget.isEnabled() for widget in locked))

    def test_lookup_ending_after_close_does_not_launch(self):
        self.behave(lookup_stdout=SAVED, lookup_delay=0.2)
        w = self.window
        w.remember_chk.setChecked(True)
        w._connect()
        w.close()
        self.assertTrue(wait_until(lambda: not w.passwords.running))
        self.assertIsNone(self.freerdp_password())
        self.assertFalse(w._running())

    def test_signal_stores_nothing(self):
        self.connect(PASSWORD, remember=True, freerdp_exit="kill")
        self.assertEqual(self.ops(), [])

    def test_unticked_connect_clears_and_connects(self):
        self.connect(PASSWORD, remember=False)
        self.assertEqual(self.ops(), ["clear"])
        self.assertEqual(self.freerdp_password(), PASSWORD)
        self.assert_password_never_on_argv_or_env(PASSWORD)


if __name__ == "__main__":
    unittest.main()
