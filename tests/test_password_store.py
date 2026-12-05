"""Account key and Password store: secret-tool and sdl-freerdp3 faked on PATH (stdlib unittest, headless)."""

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from support import launcher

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

# Answers --version like FreeRDP 3; otherwise records FREERDP_ARGS (also appended to
# freerdp_launches), writes each chunk of the JSON list in freerdp_output (flushed, with a pause
# between, so chunks arrive as separate reads) and exits with the code in freerdp_exit ("kill" ends
# it by a signal). When freerdp_runs holds a JSON list of {"output": [...], "exit": "N"}, each
# launch takes the next entry instead (the last one repeats)
FAKE_FREERDP = f"""#!{sys.executable}
import json, os, select, signal, sys, time
from pathlib import Path
here = Path(__file__).resolve().parent
if sys.argv[1:] == ["--version"]:
    print("This is FreeRDP version 3.33.1")
    sys.exit(0)
(here / "freerdp_args").write_text(os.environ.get("FREERDP_ARGS", ""))
with open(here / "freerdp_krb5", "a") as log:
    log.write(json.dumps({{k: os.environ.get(k) for k in ("KRB5_CONFIG", "KRB5CCNAME")}}) + "\\n")
with open(here / "freerdp_launches", "a") as log:
    log.write(json.dumps(os.environ.get("FREERDP_ARGS", "")) + "\\n")
# A closed stdin reads EOF at once; an open one times out
ready = select.select([sys.stdin], [], [], 2)[0]
(here / "freerdp_stdin").write_text("eof" if ready and not sys.stdin.read(1) else "open")
output = json.loads((here / "freerdp_output").read_text())
code = (here / "freerdp_exit").read_text().strip()
if (here / "freerdp_runs").exists():
    runs = json.loads((here / "freerdp_runs").read_text())
    output, code = runs[0]["output"], runs[0]["exit"]
    (here / "freerdp_runs").write_text(json.dumps(runs[1:] or runs))
for chunk in output:
    sys.stdout.write(chunk)
    sys.stdout.flush()
    time.sleep(0.2)
while (here / "freerdp_hold").exists():  # keeps the session running until the test releases it
    time.sleep(0.01)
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
            (("first.last@contoso.com", "CONTOSO"), ("", "first.last@contoso.com")),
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
        launcher.syslog.syslog.reset_mock()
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

    def hold(self, name: str) -> Path:
        """Create a hold file the fake tool waits on (removed at cleanup if the test did not)."""
        path = self.bin / name
        path.write_text("")
        self.addCleanup(path.unlink, missing_ok=True)
        return path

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


class LauncherWindowTest(FakeToolsTest):
    """The real dialog with the fake tools: Connect and wait for the outcome."""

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
                output: tuple[str, ...] = (), window=None):
        """Connect (the setUp window unless one is given) and wait for the attempt to end; the fake FreeRDP writes the output chunks, and
        typed_midway is typed into the password field while it runs, before it exits."""
        (self.bin / "freerdp_exit").write_text(freerdp_exit)
        (self.bin / "freerdp_output").write_text(json.dumps(list(output)))
        w = window or self.window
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

    def reopen(self, rdp_text: str | None = None):
        """A new launcher window on the same (isolated) QSettings: a restart, on the shared source
        .rdp, or on a new .rdp of its own with the given text, so earlier windows keep their file."""
        rdp = self.bin / "source.rdp"
        if rdp_text is not None:
            self.reopened = getattr(self, "reopened", 0) + 1
            rdp = self.bin / f"reopen-{self.reopened}.rdp"
            rdp.write_text(rdp_text, encoding="utf-8")
        w = launcher.RdpLauncher(str(rdp))
        self.addCleanup(w.deleteLater)
        return w

    def ops(self) -> list[str]:
        return [call["argv"][0] for call in self.calls()]

    def krb5_envs(self) -> list[dict]:
        log = self.bin / "freerdp_krb5"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def freerdp_args(self) -> list[str]:
        args = self.bin / "freerdp_args"
        self.assertTrue(args.exists(), "FreeRDP was never started")
        return args.read_text().split("\n")

    def freerdp_arg(self, prefix: str) -> str | None:
        args = self.bin / "freerdp_args"
        if not args.exists():
            return None
        return next((a[len(prefix):] for a in args.read_text().split("\n") if a.startswith(prefix)), None)

    def freerdp_password(self) -> str | None:
        return self.freerdp_arg("/p:")


class SavedPasswordWiringTest(LauncherWindowTest):
    """The real dialog: Connect, the session outcome, and the Saved password."""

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
        hold = self.hold("freerdp_hold")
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
        hold = self.hold("freerdp_hold")
        w.pass_edit.setText("")
        w.remember_chk.setChecked(True)
        w._connect()
        self.assertTrue(wait_until(lambda: w._running()))
        self.assertTrue(wait_until(lambda: self.freerdp_password() == SAVED))
        hold.unlink()
        self.assertTrue(wait_until(lambda: not w._running()))
        w.close()
        self.assertTrue(w._closed)

    def start_held_store(self, freerdp_exit: str = "0"):
        """Connect so that the store is running (held by the fake secret-tool) after the session ended."""
        self.hold("store_hold")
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
        hold = self.hold("freerdp_hold")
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


class SavedPasswordFlagTest(LauncherWindowTest):
    """The non-secret flag behind the Password placeholder (#24): set by a successful store,
    removed by a successful clear or an empty lookup; the wallet is not read before Connect."""

    PLACEHOLDER = "Saved password — leave empty to use it"

    def store_typed_password(self):
        self.connect(PASSWORD, remember=True, output=(LOGON_LINE,))
        self.assertEqual(self.ops(), ["store"])

    def assert_log_has_no_password(self, w):
        for password in (PASSWORD, SAVED):
            self.assertNotIn(password, w.log_view.toPlainText())

    def test_successful_store_shows_the_placeholder_after_a_restart_for_that_account_only(self):
        self.store_typed_password()
        self.assertIn("Password saved for contoso\\first.last.", self.window.log_view.toPlainText())
        self.assert_log_has_no_password(self.window)
        w = self.reopen()
        self.assertEqual(self.ops(), ["store"])  # constructing the window reads no wallet
        self.assertEqual(w.user_edit.text(), "CONTOSO\\First.Last")
        self.assertTrue(w.remember_chk.isChecked())
        self.assertEqual(w.pass_edit.placeholderText(), self.PLACEHOLDER)
        w.user_edit.setText("someone.else")
        self.assertEqual(w.pass_edit.placeholderText(), "")
        w.user_edit.setText("First.Last")
        w.domain_edit.setText("Contoso")
        self.assertEqual(w.pass_edit.placeholderText(), self.PLACEHOLDER)
        w.remember_chk.setChecked(False)
        self.assertEqual(w.pass_edit.placeholderText(), "")
        w.remember_chk.setChecked(True)
        self.assertEqual(w.pass_edit.placeholderText(), self.PLACEHOLDER)
        self.assertEqual(self.ops(), ["store"])

    def test_failed_store_sets_no_flag(self):
        self.behave(exit_code=1)
        self.store_typed_password()
        self.assertNotIn("Password saved", self.window.log_view.toPlainText())
        self.assertEqual(self.window.pass_edit.placeholderText(), "")
        self.assertEqual(self.reopen().pass_edit.placeholderText(), "")

    def test_rejected_or_expired_exit_removes_the_flag(self):
        for code in ("134", "148"):
            with self.subTest(code=code):
                (self.bin / "calls.jsonl").unlink(missing_ok=True)
                self.behave()
                self.store_typed_password()
                self.assertEqual(self.window.pass_edit.placeholderText(), self.PLACEHOLDER)
                self.behave(lookup_stdout=SAVED)
                self.connect("", remember=True, freerdp_exit=code)
                self.assertEqual(self.ops(), ["store", "lookup", "clear"])
                self.assertIn("Using the saved password.", self.window.log_view.toPlainText())
                self.assert_log_has_no_password(self.window)
                self.assertEqual(self.window.pass_edit.placeholderText(), "")
                self.assertEqual(self.reopen().pass_edit.placeholderText(), "")

    def test_unticked_connect_removes_the_flag(self):
        self.store_typed_password()
        self.connect(PASSWORD, remember=False)
        self.assertEqual(self.ops(), ["store", "clear"])
        self.window.remember_chk.setChecked(True)
        self.assertEqual(self.window.pass_edit.placeholderText(), "")
        self.assertEqual(self.reopen().pass_edit.placeholderText(), "")

    def test_lookup_finding_a_password_sets_the_flag(self):
        # A password stored before the flag existed (#27): no store, so only the lookup can set it
        self.assertEqual(self.window.pass_edit.placeholderText(), "")
        self.behave(lookup_stdout=SAVED)
        self.connect("", remember=True)
        self.assertEqual(self.ops(), ["lookup"])
        self.assertIn("Using the saved password.", self.window.log_view.toPlainText())
        self.assertEqual(self.window.pass_edit.placeholderText(), self.PLACEHOLDER)
        self.assertEqual(self.reopen().pass_edit.placeholderText(), self.PLACEHOLDER)

    def test_lookup_returning_nothing_removes_the_flag(self):
        self.store_typed_password()
        self.behave(exit_code=1)
        self.connect("", remember=True)
        self.assertEqual(self.ops(), ["store", "lookup"])
        self.assertNotIn("Using the saved password.", self.window.log_view.toPlainText())
        self.assertEqual(self.window.pass_edit.placeholderText(), "")
        self.assertEqual(self.reopen().pass_edit.placeholderText(), "")


DROP_LINE = ("[12:00:01:000] [1234:5678] [INFO][com.freerdp.client.common] - "
             "[client_auto_reconnect_ex]: Network disconnect!\n")


class BrokerReconnectTest(LauncherWindowTest):
    """ADR-0009: after a network drop the launcher repeats the Connect, at most 3 times."""

    def setUp(self):
        super().setUp()
        self.window.reconnect_timer.setInterval(10)

    def run_series(self, *runs: tuple[tuple[str, ...], str], password: str = PASSWORD,
                   remember: bool = False):
        """Connect; each launch takes the next (output, exit) run; wait until the series ends."""
        self.set_runs(*runs)
        w = self.window
        w.remember_chk.setChecked(remember)
        w.pass_edit.setText(password)
        w._connect()
        self.assertTrue(wait_until(lambda: not w._running() and not w.reconnect_timer.isActive()
                                   and not w.passwords.running and w.reconnect is None))

    def set_runs(self, *runs: tuple[tuple[str, ...], str]):
        """Each launch of the fake FreeRDP takes the next (output, exit) run; the last repeats."""
        (self.bin / "freerdp_runs").write_text(json.dumps(
            [{"output": list(output), "exit": code} for output, code in runs]))

    def start_waiting_series(self, *runs: tuple[tuple[str, ...], str], remember: bool = False):
        """Connect and return once the series waits (60 s) for its first broker reconnect."""
        w = self.window
        w.reconnect_timer.setInterval(60_000)
        self.set_runs(*runs)
        w.remember_chk.setChecked(remember)
        w.pass_edit.setText(PASSWORD)
        w._connect()
        self.assertTrue(wait_until(lambda: w.reconnect_timer.isActive()))

    def fire_reconnect_now(self):
        self.window.reconnect_timer.setInterval(10)
        self.window.reconnect_timer.start()

    def launches(self) -> list[str]:
        log = self.bin / "freerdp_launches"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def message(self) -> str | None:
        w = self.window
        return w.failure_label.text() if not w.failure_box.isHidden() else None

    def test_drop_after_logon_reconnects_with_the_same_password(self):
        self.run_series(((LOGON_LINE, DROP_LINE), "147"), ((LOGON_LINE,), "0"), remember=True)
        launches = self.launches()
        self.assertEqual(len(launches), 2)
        self.assertTrue(all(f"/p:{PASSWORD}" in args.split("\n") for args in launches))
        self.assertEqual(self.ops(), ["store"])  # the broker reconnect does not store again
        self.assertIsNone(self.message())
        self.assertIn("Reconnecting through the broker (1 of 3)", self.window.log_view.toPlainText())
        self.assertEqual(self.window.reconnect_attempts, 0)
        self.assert_password_never_on_argv_or_env(PASSWORD)

    def test_every_launch_passes_auth_pkg_list_and_wm_class_before_extra_arguments(self):
        self.window.extra_edit.setText("/extra-marker")
        self.run_series(((LOGON_LINE, DROP_LINE), "147"), ((LOGON_LINE,), "0"))
        launches = self.launches()
        self.assertEqual(len(launches), 2)
        for args in launches:
            lines = args.split("\n")
            for own in ("/auth-pkg-list:!kerberos,!u2u", f"/wm-class:{launcher.APP_NAME}"):
                self.assertEqual(lines.count(own), 1, lines)
                self.assertLess(lines.index(own), lines.index("/extra-marker"))

    def test_every_launch_keeps_the_krb5_backstop_environment(self):
        patcher = mock.patch.dict(os.environ, {"KRB5CCNAME": "FILE:/tmp/ccache-from-the-user"})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.run_series(((LOGON_LINE, DROP_LINE), "147"), ((LOGON_LINE,), "0"))
        self.assertEqual(self.krb5_envs(), [{"KRB5_CONFIG": "/dev/null", "KRB5CCNAME": None}] * 2)

    def test_drop_before_logon_is_not_retried(self):
        self.run_series(((DROP_LINE,), "147"))
        self.assertEqual(len(self.launches()), 1)
        self.assertEqual(self.message(), "Connection dropped: unstable network or incompatible TLS.")

    def test_clean_end_after_logon_is_not_retried(self):
        for code in ("0", "2", "11", "145", "131"):
            with self.subTest(code=code):
                (self.bin / "freerdp_launches").unlink(missing_ok=True)
                self.run_series(((LOGON_LINE,), code))
                self.assertEqual(len(self.launches()), 1)

    def test_hotkey_disconnect_with_drop_line_is_not_retried(self):
        # Right Shift+D exits 145 and logs the Network disconnect line too (#26)
        for code in ("0", "145"):
            with self.subTest(code=code):
                (self.bin / "freerdp_launches").unlink(missing_ok=True)
                self.run_series(((LOGON_LINE, DROP_LINE), code), ((LOGON_LINE,), "0"))
                self.assertEqual(len(self.launches()), 1)
                self.assertIsNone(self.message())
                self.assertNotIn("Reconnecting through the broker", self.window.log_view.toPlainText())

    def test_lasting_outage_gives_up_after_three_attempts(self):
        self.run_series(((LOGON_LINE, DROP_LINE), "147"), ((), "141"), ((), "147"), ((DROP_LINE,), "147"),
                        ((LOGON_LINE,), "0"))
        self.assertEqual(len(self.launches()), 4)
        self.assertEqual(self.message(), launcher.BROKER_RECONNECT_FAILED)
        self.assertTrue(self.window.connect_btn.isEnabled())
        self.assertFalse(self.window.disconnect_btn.isEnabled())

    def test_series_message_keeps_the_exit_hint(self):
        self.run_series(((LOGON_LINE, DROP_LINE), "147"), ((), "141"))
        self.assertEqual(len(self.launches()), 4)
        self.assertEqual(self.message(), launcher.BROKER_RECONNECT_FAILED + "\n"
                         "Server unreachable: check network, VPN, and host name.")

    def test_series_message_keeps_an_errinfo_hint(self):
        idle = ("[12:00:00:002] [1234:5678] [INFO][com.freerdp.core] - "
                "[rdp_recv_set_error_info_data_pdu]: ERRINFO_IDLE_TIMEOUT (0x00000003)\n")
        self.run_series(((LOGON_LINE, DROP_LINE), "147"), ((DROP_LINE, idle), "147"))
        self.assertEqual(len(self.launches()), 4)
        self.assertEqual(self.message(), launcher.BROKER_RECONNECT_FAILED + "\n"
                         "The server ended the session after its idle time limit.")

    def test_each_logged_on_session_starts_a_new_series(self):
        drop = ((LOGON_LINE, DROP_LINE), "147")
        self.run_series(drop, ((), "141"), ((), "141"), drop, ((), "141"), ((LOGON_LINE,), "0"))
        self.assertEqual(len(self.launches()), 6)
        self.assertIsNone(self.message())

    def test_rejected_or_user_ended_attempt_ends_the_series(self):
        for code in ("134", "145", "131", "kill"):
            with self.subTest(code=code):
                (self.bin / "freerdp_launches").unlink(missing_ok=True)
                self.run_series(((LOGON_LINE, DROP_LINE), "147"), ((), code), ((LOGON_LINE,), "0"))
                self.assertEqual(len(self.launches()), 2)

    def test_drop_after_logon_schedules_reconnect_with_or_without_errinfo(self):
        other = ("[12:00:00:002] [1234:5678] [INFO][com.freerdp.core] - "
                 "[rdp_recv_set_error_info_data_pdu]: ERRINFO_DISCONNECTED_BY_OTHER_CONNECTION (0x00000005)\n")
        for extra in ((), (other,)):
            with self.subTest(errinfo=bool(extra)):
                self.start_waiting_series(((LOGON_LINE, DROP_LINE) + extra, "147"))
                self.assertIsNotNone(self.window.reconnect)
                self.assertIn("(1 of 3)", self.message())
                log = self.window.log_view.toPlainText()
                self.assertEqual(log.count("NOTE: another connection to the same account"), len(extra))
                self.window.disconnect_btn.click()

    def test_stop_during_the_wait_ends_the_series(self):
        w = self.window
        self.start_waiting_series(((LOGON_LINE, DROP_LINE), "147"), ((LOGON_LINE,), "0"))
        self.assertEqual((w.disconnect_btn.text(), w.disconnect_btn.isEnabled()), ("Stop", True))
        self.assertIn("(1 of 3)", self.message())
        w.disconnect_btn.click()
        self.assertFalse(w.reconnect_timer.isActive())
        self.assertIsNone(w.reconnect)
        self.assertEqual((w.disconnect_btn.text(), w.disconnect_btn.isEnabled()), ("Disconnect", False))
        self.assertIsNone(self.message())
        self.assertIn("Automatic reconnection stopped.", w.log_view.toPlainText())
        self.assertEqual(len(self.launches()), 1)

    def test_close_during_the_wait_ends_the_series(self):
        w = self.window
        self.start_waiting_series(((LOGON_LINE, DROP_LINE), "147"))
        w.close()
        self.assertTrue(w._closed)
        self.assertFalse(w.reconnect_timer.isActive())
        self.assertIsNone(w.reconnect)

    def test_refused_close_during_the_wait_still_ends_the_series(self):
        # The typed password is stored on the Logon confirmation; the held store refuses the close
        w = self.window
        hold = self.hold("store_hold")
        self.start_waiting_series(((LOGON_LINE, DROP_LINE), "147"), remember=True)
        self.assertTrue(wait_until(lambda: w.passwords.writing()))
        w.close()
        self.assertFalse(w._closed)
        self.assertFalse(w.reconnect_timer.isActive())
        self.assertIsNone(w.reconnect)
        hold.unlink()
        self.assertTrue(wait_until(lambda: not w.passwords.running))
        self.assertEqual(len(self.launches()), 1)

    def test_disconnect_during_a_reconnect_attempt_ends_the_series(self):
        w = self.window
        self.set_runs(((LOGON_LINE, DROP_LINE), "147"), ((), "147"))
        w.pass_edit.setText(PASSWORD)
        w._connect()
        self.assertTrue(wait_until(lambda: w.reconnect_timer.isActive()))
        self.hold("freerdp_hold")
        self.assertTrue(wait_until(lambda: len(self.launches()) == 2 and w._running()))
        w.disconnect_btn.click()
        self.assertTrue(wait_until(lambda: not w._running()))
        self.assertFalse(w.reconnect_timer.isActive())
        self.assertIsNone(w.reconnect)
        self.assertEqual(len(self.launches()), 2)
        # The series was not waiting: nothing to announce as stopped
        self.assertNotIn("Automatic reconnection stopped.", w.log_view.toPlainText())

    def test_manual_connect_during_the_wait_replaces_the_series(self):
        w = self.window
        self.start_waiting_series(((LOGON_LINE, DROP_LINE), "147"), ((LOGON_LINE,), "0"))
        w.pass_edit.setText("other pw")
        w._connect()
        self.assertTrue(wait_until(lambda: not w._running() and len(self.launches()) == 2))
        self.assertFalse(w.reconnect_timer.isActive())
        self.assertIn("/p:other pw", self.launches()[1].split("\n"))
        self.assertEqual(w.reconnect_attempts, 0)
        self.assertIn("Automatic reconnection replaced by Connect.", w.log_view.toPlainText())

    def assert_series_ended_after_one_launch(self):
        w = self.window
        self.assertTrue(wait_until(lambda: w.reconnect is None))
        self.assertFalse(w.reconnect_timer.isActive())
        self.assertFalse(w._running())
        self.assertIsNone(w.session_rdp)
        self.assertEqual((w.disconnect_btn.text(), w.disconnect_btn.isEnabled()), ("Disconnect", False))
        self.assertTrue(w.connect_btn.isEnabled())
        self.assertEqual(len(self.launches()), 1)

    def test_unparsable_extra_arguments_at_a_reconnect_end_the_series(self):
        # Options edited during the wait apply to the next attempt (ADR-0009), broken ones too
        self.start_waiting_series(((LOGON_LINE, DROP_LINE), "147"), ((LOGON_LINE,), "0"))
        self.window.extra_edit.setText('"unclosed')
        self.fire_reconnect_now()
        self.assert_series_ended_after_one_launch()
        self.assertEqual(len(self.warnings), 1)
        self.assertIn("Unable to prepare the connection", self.warnings[0])

    def test_freerdp_failing_to_start_at_a_reconnect_ends_the_series(self):
        self.start_waiting_series(((LOGON_LINE, DROP_LINE), "147"), ((LOGON_LINE,), "0"))
        self.window.freerdp = str(self.bin / "missing-freerdp")
        self.fire_reconnect_now()
        self.assert_series_ended_after_one_launch()
        self.assertIn("Unable to start", self.window.log_view.toPlainText())



class UsernameAndHintsWindowTest(LauncherWindowTest):
    REDIRECT = ("[12:00:00:000] [1234:5678] [INFO][com.freerdp.core.rdp] - "
                "[rdp_redirection_apply_settings]: TargetNetAddresses[0]=10.0.0.5\n")
    IDLE = "[12:00:00:001] [1234:5678] [INFO][com.freerdp.core] - [rdp_recv_set_error_info_data_pdu]: ERRINFO_IDLE_TIMEOUT (0x00000003)\n"

    def message(self) -> str | None:
        w = self.window
        return w.failure_label.text() if not w.failure_box.isHidden() else None

    def test_username_placeholder_suggests_domain_user_without_at(self):
        placeholder = self.window.user_edit.placeholderText()
        self.assertIn("DOMAIN\\user", placeholder)
        self.assertIn("bare user name", placeholder)
        self.assertNotIn("@", placeholder)

    def test_upn_reaches_freerdp_as_typed_and_keeps_account_identity(self):
        w = self.window
        w.user_edit.setText("first.last@contoso.com")
        w.domain_edit.setText("CONTOSO")
        self.connect(PASSWORD, remember=True, output=(self.REDIRECT,
                     LOG_PREFIX + "Logon Info V2 [CONTOSO\\first.last [3]]\n"))
        self.assertEqual(self.freerdp_arg("/u:"), "first.last@contoso.com")
        self.assertIsNone(self.freerdp_arg("/d:"))
        self.assertEqual(self.ops(), ["store"])  # the Logon confirmation matched the part before @

    def test_upn_hint_shown_for_upn_after_redirect_and_credentials_exit(self):
        self.window.user_edit.setText("first.last@contoso.com")
        self.connect(PASSWORD, remember=False, freerdp_exit="132", output=(self.REDIRECT,))
        self.assertTrue(self.message().endswith(launcher.UPN_HINT))
        self.assertIn("DOMAIN\\user", self.message())
        self.assertIn("Domain field", self.message())
        self.window.user_edit.setText("CONTOSO\\first.last")
        self.connect(PASSWORD, remember=False, freerdp_exit="132", output=(self.REDIRECT,))
        self.assertNotIn(launcher.UPN_HINT, self.message())

    def test_errinfo_hint_changes_no_saved_password_decision(self):
        # Same exit code and output without the ERRINFO line gives the same wallet operations
        for code, typed, output, expected in [
            ("134", "", (), ["lookup", "clear"]),
            ("0", PASSWORD, (LOGON_LINE,), ["store"]),
        ]:
            for extra in ((), (self.IDLE,)):
                with self.subTest(code=code, errinfo=bool(extra)):
                    (self.bin / "calls.jsonl").unlink(missing_ok=True)
                    self.behave(lookup_stdout=SAVED)
                    self.connect(typed, remember=True, freerdp_exit=code, output=output + extra)
                    self.assertEqual(self.ops(), expected)
                    if extra and code == "134":
                        self.assertEqual(self.message().count("idle time limit"), 1)
                        self.assertEqual(self.window.log_view.toPlainText().count("NOTE: the server ended the session after its idle time limit."), 1)


class JournalWiringTest(LauncherWindowTest):
    """ADR-0011: the real dialog writes one journal line per connection attempt."""

    def setUp(self):
        super().setUp()
        self.window.reconnect_timer.setInterval(10)
        self.journal = launcher.syslog.syslog

    def lines(self) -> list[tuple[int, str]]:
        return [call.args for call in self.journal.call_args_list]

    def test_clean_exit_is_one_info_line(self):
        self.connect(PASSWORD, remember=False, output=(LOGON_LINE,))
        self.assertEqual(self.lines(), [(launcher.syslog.LOG_INFO, "exit=0 errors=- hints=[]")])

    def test_failure_is_one_warning_line_with_errors_and_hints(self):
        errinfo = LOG_PREFIX + "ERRINFO_IDLE_TIMEOUT (0x00000003)\n"
        self.connect(PASSWORD, remember=False, freerdp_exit="131",
                     output=(errinfo, "[ERROR][x] - ERRCONNECT_CONNECT_FAILED\n", errinfo))
        self.assertEqual(self.lines(), [(
            launcher.syslog.LOG_WARNING,
            'exit=131 errors=ERRINFO_IDLE_TIMEOUT,ERRCONNECT_CONNECT_FAILED hints=["ERRINFO_IDLE_TIMEOUT"]')])

    def test_signal_line(self):
        self.connect(PASSWORD, remember=False, freerdp_exit="kill")
        self.assertEqual(self.lines(), [(launcher.syslog.LOG_WARNING, "signal=9 errors=- hints=[]")])

    def test_upn_hint_marker(self):
        self.window.user_edit.setText("first.last@contoso.com")
        self.connect(PASSWORD, remember=False, freerdp_exit="132",
                     output=(UsernameAndHintsWindowTest.REDIRECT,))
        self.assertEqual(self.lines(), [(launcher.syslog.LOG_WARNING,
                                         'exit=132 errors=- hints=["UPN_AFTER_REDIRECT"]')])

    def test_failed_start_is_one_warning_line(self):
        self.window.freerdp = str(self.bin / "missing-freerdp")
        self.connect(PASSWORD, remember=False)
        self.assertEqual(self.lines(), [(launcher.syslog.LOG_WARNING, "start=failed errors=- hints=[]")])

    def test_failed_preparation_is_one_warning_line(self):
        w = self.window
        w.pass_edit.setText(PASSWORD)
        with mock.patch.object(launcher, "write_session_rdp", side_effect=OSError("gone")):
            w._connect()
        self.assertEqual(self.warnings, ["Unable to prepare the connection:\ngone"])
        self.assertEqual(self.lines(), [(launcher.syslog.LOG_WARNING, "start=failed errors=- hints=[]")])

    def test_failed_preparation_of_a_broker_reconnect_is_one_more_line(self):
        w = self.window
        (self.bin / "freerdp_runs").write_text(json.dumps([
            {"output": [LOGON_LINE, DROP_LINE], "exit": "147"}]))
        w.pass_edit.setText(PASSWORD)
        w._connect()
        self.assertTrue(wait_until(lambda: not w._running() and w.reconnect_timer.isActive()))
        with mock.patch.object(launcher, "write_session_rdp", side_effect=OSError("gone")):
            self.assertTrue(wait_until(lambda: w.reconnect is None))
        self.assertEqual([line for _, line in self.lines()],
                         ["exit=147 errors=- hints=[]", "start=failed errors=- hints=[]"])

    def test_each_broker_reconnect_attempt_has_its_own_line(self):
        w = self.window
        (self.bin / "freerdp_runs").write_text(json.dumps([
            {"output": [LOGON_LINE, DROP_LINE], "exit": "147"},
            {"output": [DROP_LINE], "exit": "147"},
            {"output": [LOGON_LINE], "exit": "0"}]))
        w.pass_edit.setText(PASSWORD)
        w._connect()
        self.assertTrue(wait_until(lambda: not w._running() and not w.reconnect_timer.isActive()
                                   and w.reconnect is None))
        self.assertEqual([line for _, line in self.lines()],
                         ["exit=147 errors=- hints=[]", "exit=147 errors=- hints=[]",
                          "exit=0 errors=- hints=[]"])
        self.assertEqual([p for p, _ in self.lines()],
                         [launcher.syslog.LOG_WARNING, launcher.syslog.LOG_WARNING, launcher.syslog.LOG_INFO])

    def test_line_never_carries_host_account_password_or_arguments(self):
        w = self.window
        w.user_edit.setText("first.last@contoso.com")
        w.domain_edit.setText("CONTOSO")
        w.extra_edit.setText("/gfx:AVC444 /my-extra-flag")
        output = (
            "[ERROR][x] - ERRCONNECT_LOGON_FAILURE host.invalid first.last@contoso.com CONTOSO "
            f"{PASSWORD} /p:{PASSWORD} /v:host.invalid /gfx:AVC444 /my-extra-flag FREERDP_ARGS\n",
            UsernameAndHintsWindowTest.REDIRECT)
        self.connect(PASSWORD, remember=False, freerdp_exit="132", output=output)
        [(_, line)] = self.lines()
        self.assertEqual(line, 'exit=132 errors=ERRCONNECT_LOGON_FAILURE hints=["UPN_AFTER_REDIRECT"]')
        for secret in ("host.invalid", "first.last", "contoso", "CONTOSO", PASSWORD, "/p:", "/v:",
                       "/gfx", "my-extra-flag", "FREERDP_ARGS", "10.0.0.5"):
            self.assertNotIn(secret, line)


class DisplayOptionsWindowTest(LauncherWindowTest):
    """Follow display, all monitors and dynamic resolution (#48)."""

    def test_follow_display_is_default_and_passes_no_scale_desktop(self):
        w = self.window
        self.assertTrue(w.follow_display_chk.isChecked())
        self.assertFalse(w.scale_spin.isEnabled())
        self.connect(PASSWORD, remember=False)
        self.assertIsNone(self.freerdp_arg("/scale-desktop:"))

    def test_fixed_scale_passes_scale_desktop_for_every_value_including_100(self):
        w = self.window
        w.follow_display_chk.setChecked(False)
        self.assertTrue(w.scale_spin.isEnabled())
        self.assertEqual(w.scale_spin.minimum(), 100)
        for value in (100, 150):
            with self.subTest(value=value):
                w.scale_spin.setValue(value)
                self.connect(PASSWORD, remember=False)
                self.assertEqual(self.freerdp_arg("/scale-desktop:"), str(value))

    def test_choice_is_remembered_across_restarts(self):
        w = self.window
        w.follow_display_chk.setChecked(False)
        w.scale_spin.setValue(140)
        self.connect(PASSWORD, remember=False)
        again = self.reopen()
        self.assertFalse(again.follow_display_chk.isChecked())
        self.assertEqual(again.scale_spin.value(), 140)
        self.assertTrue(again.scale_spin.isEnabled())

    def test_scale_saved_by_earlier_version_does_not_untick_follow_display(self):
        settings = launcher.QSettings(launcher.APP_NAME, launcher.APP_NAME)
        settings.setValue("scale", 120)
        settings.sync()
        again = self.reopen()
        self.assertTrue(again.follow_display_chk.isChecked())
        self.assertEqual(again.scale_spin.value(), 120)
        self.assertFalse(again.scale_spin.isEnabled())

    def test_monitor_and_resolution_boxes_take_the_source_file_and_are_not_remembered(self):
        on = self.reopen("full address:s:host.invalid\nuse multimon:i:1\ndynamic resolution:i:1\n")
        self.assertTrue(on.multimon_chk.isChecked())
        self.assertTrue(on.dynamic_chk.isChecked())
        off = self.reopen("full address:s:host.invalid\nuse multimon:i:2\n")
        self.assertFalse(off.multimon_chk.isChecked())
        self.assertFalse(off.dynamic_chk.isChecked())
        on.multimon_chk.setChecked(False)
        on.user_edit.setText("CONTOSO\\First.Last")
        self.connect(PASSWORD, remember=False, window=on)
        again = self.reopen("full address:s:host.invalid\nuse multimon:i:1\n")
        self.assertTrue(again.multimon_chk.isChecked())

    def test_unticking_and_reticking_follow_display(self):
        w = self.window
        w.follow_display_chk.setChecked(False)
        self.assertTrue(w.scale_spin.isEnabled())
        w.follow_display_chk.setChecked(True)
        self.assertFalse(w.scale_spin.isEnabled())
        self.connect(PASSWORD, remember=False)
        self.assertIsNone(self.freerdp_arg("/scale-desktop:"))

    def test_dynamic_resolution_value_other_than_1_leaves_it_unticked(self):
        w = self.reopen("full address:s:host.invalid\ndynamic resolution:i:2\n")
        self.assertFalse(w.dynamic_chk.isChecked())

    def test_dynamic_resolution_is_not_remembered(self):
        on = self.reopen("full address:s:host.invalid\ndynamic resolution:i:1\n")
        on.dynamic_chk.setChecked(False)
        on.user_edit.setText("CONTOSO\\First.Last")
        self.connect(PASSWORD, remember=False, window=on)
        again = self.reopen("full address:s:host.invalid\ndynamic resolution:i:1\n")
        self.assertTrue(again.dynamic_chk.isChecked())

    def test_checkboxes_reach_the_session_overrides(self):
        w = self.reopen()
        w.multimon_chk.setChecked(True)
        overrides = w._session_overrides()
        self.assertEqual((overrides["use multimon"], overrides["dynamic resolution"]), ("i:1", "i:0"))
        w.multimon_chk.setChecked(False)
        w.dynamic_chk.setChecked(True)
        overrides = w._session_overrides()
        self.assertEqual((overrides["use multimon"], overrides["dynamic resolution"]), ("i:0", "i:1"))


class LowBandwidthLookWindowTest(LauncherWindowTest):
    """Low bandwidth look and the Extra arguments example (#49)."""

    LOOK = ("-menu-anims", "-aero", "-themes", "-window-drag")

    def test_look_is_unticked_by_default_and_remembered_across_restarts(self):
        self.assertFalse(self.window.look_chk.isChecked())
        self.assertEqual(self.window.look_chk.text(), "Low bandwidth look")
        self.window.look_chk.setChecked(True)
        self.connect(PASSWORD, remember=False)
        self.assertTrue(self.reopen().look_chk.isChecked())
        self.window.look_chk.setChecked(False)
        self.connect(PASSWORD, remember=False)
        self.assertFalse(self.reopen().look_chk.isChecked())

    def test_ticked_look_passes_its_options_before_extra_arguments(self):
        self.window.look_chk.setChecked(True)
        self.window.extra_edit.setText("/extra-marker /extra-marker-2")
        self.connect(PASSWORD, remember=False)
        args = self.freerdp_args()
        first_extra = args.index("/extra-marker")
        self.assertEqual(args[first_extra + 1], "/extra-marker-2", args)
        for option in self.LOOK:
            self.assertEqual(args.count(option), 1, args)
            self.assertLess(args.index(option), first_extra)

    def test_unticked_look_passes_none_of_its_options(self):
        self.connect(PASSWORD, remember=False)
        args = self.freerdp_args()
        for option in self.LOOK:
            self.assertNotIn(option, args)

    def test_extra_arguments_placeholder_suggests_no_codec_option(self):
        placeholder = self.window.extra_edit.placeholderText()
        self.assertTrue(placeholder)
        for option in ("/gfx", "/rfx", "/bpp", "/codec"):
            self.assertNotIn(option, placeholder)

    def test_launcher_never_passes_bpp_on_its_own(self):
        for ticked in (False, True):
            with self.subTest(look=ticked):
                (self.bin / "freerdp_args").unlink(missing_ok=True)  # forget the previous launch
                self.window.look_chk.setChecked(ticked)
                self.window.follow_display_chk.setChecked(not ticked)
                self.connect(PASSWORD, remember=False)
                self.assertFalse([a for a in self.freerdp_args() if a.startswith("/bpp")])


class LaunchPrinciplesTest(LauncherWindowTest):
    """CLAUDE.md architecture principles that a refactor could otherwise drop silently (#34)."""

    def test_logged_arguments_mask_the_password(self):
        self.connect(PASSWORD, remember=False)
        log = self.window.log_view.toPlainText()
        self.assertIn(f"/p:{PASSWORD}", self.freerdp_args())
        args_lines = [line for line in log.splitlines() if "args: " in line]
        self.assertEqual(len(args_lines), 1, log)
        self.assertIn("/p:********", args_lines[0])
        self.assertNotIn(PASSWORD, log)

    def test_arguments_keep_multitransport_off(self):
        self.connect(PASSWORD, remember=False)
        self.assertIn("-multitransport", self.freerdp_args())

    def test_freerdp_gets_no_kerberos_environment_and_a_closed_stdin(self):
        patcher = mock.patch.dict(os.environ, {"KRB5_CONFIG": "/etc/krb5.conf",
                                               "KRB5CCNAME": "FILE:/tmp/ccache-from-the-user"})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.connect(PASSWORD, remember=False)
        self.assertEqual(self.krb5_envs(), [{"KRB5_CONFIG": "/dev/null", "KRB5CCNAME": None}])
        self.assertEqual((self.bin / "freerdp_stdin").read_text(), "eof")


if __name__ == "__main__":
    unittest.main()
