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
# lookup output, the lookup delay and the exit code
FAKE_SECRET_TOOL = f"""#!{sys.executable}
import json, os, sys, time
from pathlib import Path
here = Path(__file__).resolve().parent
behavior = json.loads((here / "behavior.json").read_text())
stdin = sys.stdin.buffer.read().decode()
start = time.time()
if sys.argv[1] == "store":
    while (here / "store_hold").exists():  # keeps the store running until the test releases it
        time.sleep(0.01)
with open(here / "calls.jsonl", "a") as log:
    log.write(json.dumps({{"argv": sys.argv[1:], "env": dict(os.environ), "stdin": stdin,
                          "start": start, "end": time.time()}}) + "\\n")
if sys.argv[1] == "lookup":
    time.sleep(behavior.get("lookup_delay", 0))
    sys.stdout.write(behavior.get("lookup_stdout", ""))
sys.exit(behavior.get("exit", 0))
"""

# Answers --version like FreeRDP 3; otherwise records FREERDP_ARGS, writes each chunk of the
# JSON list in freerdp_output (flushed, with a pause between, so chunks arrive as separate reads)
# and exits with the code in freerdp_exit ("kill" ends it by a signal)
FAKE_FREERDP = f"""#!{sys.executable}
import json, os, signal, sys, time
from pathlib import Path
here = Path(__file__).resolve().parent
if sys.argv[1:] == ["--version"]:
    print("This is FreeRDP version 3.33.1")
    sys.exit(0)
(here / "freerdp_args").write_text(os.environ.get("FREERDP_ARGS", ""))
for chunk in json.loads((here / "freerdp_output").read_text()):
    sys.stdout.write(chunk)
    sys.stdout.flush()
    time.sleep(0.2)
while (here / "freerdp_hold").exists():  # keeps the session running until the test releases it
    time.sleep(0.01)
code = (here / "freerdp_exit").read_text().strip()
if code == "kill":
    os.kill(os.getpid(), signal.SIGKILL)
sys.exit(int(code))
"""


LOG_PREFIX = "[12:00:00:000] [1234:5678] [INFO][com.freerdp.client.common] - [client_common_save_session_info]: "
# Logon confirmation for the dialog's account CONTOSO\\First.Last
LOGON_LINE = LOG_PREFIX + "Logon Info V2 [CONTOSO\\first.last [3]]\n"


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


class LogonConfirmedTest(unittest.TestCase):
    def test_table(self):
        key = ("contoso", "first.last")
        table = [
            ("Logon Info V1 [CONTOSO\\first.last [1]]", key, True),
            ("Logon Info V2 [CONTOSO\\first.last [3]]", key, True),
            (LOGON_LINE, key, True),
            ("Logon Info V2 [contoso\\FIRST.LAST [12]]", key, True),
            ("Logon Info V2 [OTHERDOM\\first.last [3]]", key, True),
            ("Logon Info V2 [first.last [3]]", ("", "first.last"), True),
            ("Logon Info V2 [CONTOSO\\first.last [3]]", ("", "first.last@contoso.example"), True),
            ("Logon Info V2 [CONTOSO\\first.last [3]]", ("", "other@contoso.example"), False),
            ("Logon Info V2 [CONTOSO\\Jane Q. Doe [7]]", ("contoso", "jane q. doe"), True),
            ("Logon Info V2 [CONTOSO\\someone.else [3]]", key, False),
            ("Logon Info V2 [CONTOSO\\first.lastx [3]]", key, False),
            ("Logon Info V2 [CONTOSO\\first.last]", key, False),
            ("Logon Info V2 [CONTOSO\\ [3]]", ("contoso", ""), False),
            ("Logon Info V2 [<INVALID DATA>]", key, False),
            ("Logon Plain Notify []", key, False),
            ("Logon Extended Info [CONTOSO\\first.last [3]]", key, False),
            ("Logon Info V3 [CONTOSO\\first.last [3]]", key, False),
            ("Connected to CONTOSO\\first.last", key, False),
            ("", key, False),
            # A full line is taken as is: the function tag is required
            ("[12:00:00:000] [1234:5678] [ERROR][com.freerdp.core] - [x]: Logon Info V2 [CONTOSO\\first.last [3]]",
             key, False),
        ]
        for line, account, expected in table:
            with self.subTest(line=line, account=account):
                full = line if line.startswith("[") else LOG_PREFIX + line
                self.assertIs(launcher.logon_confirmed(full, account), expected)
        # Without any tag the bare text is no confirmation either
        self.assertFalse(launcher.logon_confirmed("Logon Info V2 [CONTOSO\\first.last [3]]", key))


class FakeToolsTest(unittest.TestCase):
    """Fake secret-tool and sdl-freerdp3 first on PATH, a headless Qt event loop."""

    def setUp(self):
        self.app = launcher.QApplication.instance() or launcher.QApplication([])
        # Settings persist in the shared XDG_CONFIG_HOME: start each test from none
        settings = launcher.QSettings(launcher.APP_NAME, launcher.APP_NAME)
        settings.clear()
        settings.sync()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.bin = Path(tmp.name)
        for name, body in (("secret-tool", FAKE_SECRET_TOOL), ("sdl-freerdp3", FAKE_FREERDP)):
            (self.bin / name).write_text(body)
            (self.bin / name).chmod(0o755)
        self.behave()
        (self.bin / "freerdp_exit").write_text("0")
        (self.bin / "freerdp_output").write_text("[]")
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

    def test_queue_continues_after_a_callback_raises(self):
        reported = []
        saved = sys.excepthook
        sys.excepthook = lambda *exc: reported.append(exc)
        self.addCleanup(setattr, sys, "excepthook", saved)

        def boom(_password):
            raise RuntimeError("callback failed")

        self.behave(lookup_stdout=SAVED)
        self.store.lookup(self.KEY, boom)
        self.store.store(self.KEY, PASSWORD)
        self.settle()
        self.assertEqual([call["argv"][0] for call in self.calls()], ["lookup", "store"])
        self.assertTrue(reported)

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

    def connect(self, password: str, remember: bool, freerdp_exit: str = "0", typed_midway: str = "",
                output: tuple[str, ...] = ()):
        """Connect and wait for the attempt to end; the fake FreeRDP writes the output chunks, and
        typed_midway is typed into the password field while it runs, before it exits."""
        (self.bin / "freerdp_exit").write_text(freerdp_exit)
        (self.bin / "freerdp_output").write_text(json.dumps(list(output)))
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
        self.connect("", remember=True, output=(LOGON_LINE,))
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

    def test_typed_password_stored_once_on_logon_confirmation(self):
        # The line repeats (a reconnect logs on again): still one store
        self.connect(PASSWORD, remember=True, output=(LOGON_LINE, LOGON_LINE))
        self.assertEqual(self.freerdp_password(), PASSWORD)
        [call] = self.calls()
        self.assertEqual((call["argv"][0], call["stdin"]), ("store", PASSWORD))
        self.assert_password_never_on_argv_or_env(PASSWORD)
        self.assertIsNone(self.window.session_password)
        self.assertEqual(self.window.pass_edit.text(), "")

    def test_store_happens_when_the_line_is_seen(self):
        # The fake FreeRDP writes its output, then holds: the store must start before it exits
        w = self.window
        hold = self.bin / "freerdp_hold"
        hold.write_text("")
        self.addCleanup(hold.unlink, missing_ok=True)
        (self.bin / "freerdp_output").write_text(json.dumps([LOGON_LINE]))
        w.remember_chk.setChecked(True)
        w.pass_edit.setText(PASSWORD)
        w._connect()
        self.assertTrue(wait_until(lambda: self.ops() == ["store"]))
        self.assertTrue(w._running())
        self.assertIsNone(w.session_password)
        hold.unlink()
        self.assertTrue(wait_until(lambda: not w.passwords.running and not w._running()))
        self.assertEqual(self.ops(), ["store"])

    def test_logon_then_rejected_exit_stores_then_clears(self):
        self.connect(PASSWORD, remember=True, freerdp_exit="134", output=(LOGON_LINE,))
        self.assertEqual(self.ops(), ["store", "clear"])
        [store, _clear] = self.calls()
        self.assertEqual(store["stdin"], PASSWORD)

    def test_held_store_then_rejected_exit_clears_only_after_store_ended(self):
        # The store is still held when FreeRDP exits with 134: the clear must wait for it
        w = self.start_held_store("134")
        self.assertEqual(self.ops(), [])  # the held store has not logged yet, the clear is queued
        self.release_store()
        self.assertTrue(wait_until(lambda: not w.passwords.running and not w.passwords.writing()))
        [store, clear] = self.calls()
        self.assertEqual((store["argv"][0], clear["argv"][0]), ("store", "clear"))
        self.assertGreaterEqual(clear["start"], store["end"])

    def assert_close_refused_until_write_ends(self, w, attempt):
        attempt()
        self.assertFalse(w._closed)
        self.assertTrue(w.isMinimized())
        self.assertIn("Waiting for the wallet to finish before closing…",
                      w.log_view.toPlainText())
        self.release_store()
        self.assertTrue(wait_until(lambda: not w.passwords.writing()))
        self.assertEqual(self.ops(), ["store"])
        self.assertFalse(w._closed)  # the window never closes on its own
        attempt()
        self.assertTrue(w._closed)

    def test_close_is_ignored_while_wallet_writes_are_pending(self):
        w = self.start_held_store()
        self.assert_close_refused_until_write_ends(w, w.close)

    def test_escape_is_ignored_while_wallet_writes_are_pending(self):
        w = self.start_held_store()
        self.assert_close_refused_until_write_ends(w, w.reject)

    def test_close_during_lookup_behind_a_held_store_cancels_the_launch(self):
        w = self.start_held_store()
        (self.bin / "freerdp_args").unlink(missing_ok=True)  # forget the first session's arguments
        self.behave(lookup_stdout=SAVED)
        w.pass_edit.setText("")
        w.remember_chk.setChecked(True)
        w._connect()  # the lookup queues behind the held store
        self.assertFalse(w.connect_btn.isEnabled())
        w.close()
        self.assertFalse(w._closed)
        self.release_store()
        self.assertTrue(wait_until(lambda: not w.passwords.running and not w.passwords.writing()))
        self.assertIsNone(self.freerdp_password())
        self.assertFalse(w._running())
        self.assertIn("Connect cancelled: a close was requested while the wallet was busy.",
                      w.log_view.toPlainText())
        self.assertTrue(w.connect_btn.isEnabled())
        self.assertFalse(w._closed)
        # A new Connect resets the cancellation and launches from the saved password
        (self.bin / "freerdp_hold").write_text("")
        self.addCleanup((self.bin / "freerdp_hold").unlink, missing_ok=True)
        w.pass_edit.setText("")
        w.remember_chk.setChecked(True)
        w._connect()
        self.assertTrue(wait_until(lambda: w._running()))
        self.assertTrue(wait_until(lambda: self.freerdp_password() == SAVED))
        (self.bin / "freerdp_hold").unlink()
        self.assertTrue(wait_until(lambda: not w._running()))
        w.close()
        self.assertTrue(w._closed)

    def start_held_store(self, freerdp_exit: str = "0"):
        """Connect so that the store is running (held by the fake secret-tool) after the session ended."""
        hold = self.bin / "store_hold"
        hold.write_text("")
        self.addCleanup(hold.unlink, missing_ok=True)
        w = self.window
        (self.bin / "freerdp_exit").write_text(freerdp_exit)
        (self.bin / "freerdp_output").write_text(json.dumps([LOGON_LINE]))
        w.remember_chk.setChecked(True)
        w.pass_edit.setText(PASSWORD)
        w._connect()
        self.assertTrue(wait_until(lambda: w.passwords.writing() and not w._running()))
        return w

    def test_escape_closes_an_idle_window(self):
        self.window.reject()
        self.assertTrue(self.window._closed)

    def test_escape_during_a_running_session_minimizes_and_keeps_it(self):
        (self.bin / "freerdp_exit").write_text("0")
        (self.bin / "freerdp_output").write_text("[]")
        hold = self.bin / "freerdp_hold"
        hold.write_text("")
        self.addCleanup(hold.unlink, missing_ok=True)
        w = self.window
        w.pass_edit.setText(PASSWORD)
        w._connect()
        self.assertTrue(wait_until(lambda: w._running()))
        w.reject()
        self.assertTrue(w.isMinimized())
        self.assertTrue(w._running())
        self.assertFalse(w._closed)
        self.assertNotIn("wallet", w.log_view.toPlainText())
        hold.unlink()
        self.assertTrue(wait_until(lambda: not w._running()))
        self.assertFalse(w._closed)

    def release_store(self):
        (self.bin / "store_hold").unlink()

    def test_session_environment_is_dropped_after_the_session(self):
        self.connect(PASSWORD, remember=False)
        self.assertEqual(self.window.process.processEnvironment().toStringList(), [])
        self.connect(PASSWORD, remember=False)
        self.assertEqual(self.freerdp_password(), PASSWORD)

    def test_no_logon_confirmation_stores_nothing(self):
        for code in ("0", "2", "11", "145", "131", "132"):
            with self.subTest(code=code):
                (self.bin / "calls.jsonl").unlink(missing_ok=True)
                self.connect(PASSWORD, remember=True, freerdp_exit=code,
                             output=(LOG_PREFIX + "Logon Plain Notify []\n",))
                self.assertEqual(self.ops(), [])
                self.assertEqual(self.freerdp_password(), PASSWORD)

    def test_logon_confirmation_for_another_user_stores_nothing(self):
        self.connect(PASSWORD, remember=True,
                     output=(LOG_PREFIX + "Logon Info V2 [CONTOSO\\someone.else [3]]\n",))
        self.assertEqual(self.ops(), [])

    def test_logon_line_split_across_reads_is_detected(self):
        half = LOGON_LINE.index("first.last") + 3  # inside the Logon data
        self.connect(PASSWORD, remember=True, output=(LOGON_LINE[:half], LOGON_LINE[half:]))
        self.assertEqual(self.ops(), ["store"])

    def test_logon_line_without_trailing_newline_is_detected(self):
        self.connect(PASSWORD, remember=True, output=(LOGON_LINE.rstrip("\n"),))
        self.assertEqual(self.ops(), ["store"])

    def test_exit_132_deletes_nothing(self):
        self.behave(lookup_stdout=SAVED)
        self.connect("", remember=True, freerdp_exit="132")
        self.assertEqual(self.ops(), ["lookup"])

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
        self.connect(PASSWORD, remember=False, output=(LOGON_LINE,))
        self.assertEqual(self.ops(), ["clear"])
        self.assertEqual(self.freerdp_password(), PASSWORD)
        self.assert_password_never_on_argv_or_env(PASSWORD)


if __name__ == "__main__":
    unittest.main()
