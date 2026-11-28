"""Failure message: exit code or signal + attempt output -> inline message text (stdlib unittest, headless)."""

import importlib.util
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# The smoke test writes QSettings and a session .rdp: keep both away from the real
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

ERR_1 = "[10:00:00:001] [1:2] [ERROR][com.freerdp.core] - [nego_connect]: Failed to connect"
ERR_2 = "[10:00:00:002] [1:2] [ERROR][com.freerdp.core] - [abortConnect]: ERRCONNECT_CONNECT_CANCELLED"
INFO = "[10:00:00:000] [1:2] [INFO][com.freerdp.client.common] - [x]: hello"
RETRY_LAST = ("[10:00:00:003] [1:2] [INFO][com.freerdp.client.common] - "
              "[client_auto_reconnect_do]: Attempting reconnect (4 of 5)")
RETRY_EARLY = ("[10:00:00:003] [1:2] [INFO][com.freerdp.client.common] - "
               "[client_auto_reconnect_do]: Attempting reconnect (3 of 5)")
RETRY_RESTART = ("[10:00:00:005] [1:2] [INFO][com.freerdp.client.common] - "
                 "[client_auto_reconnect_do]: Attempting reconnect (0 of 5)")
RETRY_NEXT = ("[10:00:00:006] [1:2] [INFO][com.freerdp.client.common] - "
              "[client_auto_reconnect_do]: Attempting reconnect (1 of 5)")
CERT_NEW = "[10:00:00:004] [1:2] [INFO][com.freerdp.crypto] - [tls]: No certificate stored, automatically accepting."


class FailureMessageTest(unittest.TestCase):
    def test_hinted_exit_code(self):
        self.assertEqual(
            launcher.failure_message(154, False, INFO),
            "Credentials rejected: check username, domain, and password. "
            "Do not keep retrying, the account may get locked.")

    def test_exit_hint_combined_with_log_hint(self):
        self.assertEqual(
            launcher.failure_message(143, False, f"{INFO}\n{CERT_NEW}\n{ERR_1}\n"),
            "TLS handshake failed or the server certificate changed. If the change is "
            "expected, delete its file in ~/.config/freerdp/server/ and reconnect.\n"
            "First connection to this server: certificate stored. The \"HOST IDENTIFICATION\" "
            "warnings in the log are expected this time only.")

    def test_log_hint_without_exit_hint(self):
        self.assertEqual(
            launcher.failure_message(23, False, "[ERROR][com.winpr.commandline] - "
                                     "[CommandLineParseArgumentsA]: Failed at index 2 [x]: Unexpected keyword"),
            "Invalid FreeRDP arguments: see the log.\n"
            "FreeRDP could not parse an argument: check \"Extra arguments\".")

    def test_unhinted_without_error_line(self):
        self.assertEqual(launcher.failure_message(131, False, f"{INFO}\n"),
                         "Session failed (code 131): see the log")

    def test_unhinted_last_error_line_wins(self):
        self.assertEqual(launcher.failure_message(131, False, f"{ERR_1}\n{INFO}\n{ERR_2}\n{INFO}\n"),
                         f"Session failed (code 131): see the log\n{ERR_2}")

    def test_success_and_clean_endings_show_nothing(self):
        for code in (0, 1, 2, 11, 145):
            with self.subTest(code=code):
                self.assertIsNone(launcher.failure_message(code, False, f"{CERT_NEW}\n{ERR_1}\n"))

    def test_signal(self):
        # 11 is a clean exit code but SIGSEGV as a signal: still a failure
        self.assertEqual(launcher.failure_message(11, True, f"{ERR_1}\n"),
                         f"Session terminated by signal 11: see the log\n{ERR_1}")
        self.assertEqual(launcher.failure_message(15, True, ""),
                         "Session terminated by signal 15: see the log")

    def test_retry_cap_reached(self):
        self.assertEqual(
            launcher.failure_message(141, False, f"{RETRY_EARLY}\n{RETRY_LAST}\n{ERR_1}\n"),
            "Server unreachable: check network, VPN, and host name.\n"
            "Automatic reconnection used its last of 5 attempts: check network and VPN, "
            "then connect again.")

    def test_retry_cap_superseded_by_later_reconnect_cycle(self):
        self.assertEqual(
            launcher.failure_message(131, False, f"{RETRY_LAST}\n{RETRY_RESTART}\n{RETRY_NEXT}\n{ERR_1}\n"),
            f"Session failed (code 131): see the log\n{ERR_1}")

    def test_retry_before_cap_is_not_a_hint(self):
        self.assertEqual(launcher.failure_message(131, False, f"{RETRY_EARLY}\n{ERR_1}\n"),
                         f"Session failed (code 131): see the log\n{ERR_1}")


class AttemptDigestTest(unittest.TestCase):
    def test_lines_split_across_reads_are_detected(self):
        digest = launcher.AttemptDigest()
        self.assertEqual(digest.feed(f"{INFO}\n{CERT_NEW[:30]}"), [])
        self.assertEqual(digest.feed(f"{CERT_NEW[30:]}\n{ERR_1[:20]}"),
                         ["No certificate stored, automatically accepting"])
        self.assertEqual(digest.feed(f"{ERR_1[20:]}\n"), [])
        self.assertEqual(digest.text(), f"{CERT_NEW}\n{ERR_1}")

    def test_partial_trailing_line_taken_at_finish(self):
        digest = launcher.AttemptDigest()
        digest.feed(f"{INFO}\n{ERR_2}")
        self.assertEqual(digest.text(), "")
        self.assertEqual(digest.finish(), [])
        self.assertEqual(digest.text(), ERR_2)

    def test_marker_reported_once(self):
        digest = launcher.AttemptDigest()
        self.assertEqual(digest.feed(f"{CERT_NEW}\n"), ["No certificate stored, automatically accepting"])
        self.assertEqual(digest.feed(f"{CERT_NEW}\n"), [])

    def test_bounded_for_many_lines(self):
        digest = launcher.AttemptDigest()
        for i in range(10000):
            digest.feed(f"{INFO}\n{CERT_NEW}\n{ERR_1} #{i}\n{RETRY_EARLY}\n")
        self.assertEqual(digest.feed(f"{RETRY_LAST}\n"), [])  # no live note for the retry cap
        self.assertEqual(digest.text(), f"{CERT_NEW}\n{ERR_1} #9999\n{RETRY_LAST}")

    def test_digest_feeds_retry_cap_hint(self):
        digest = launcher.AttemptDigest()
        digest.feed(f"{RETRY_EARLY}\n{RETRY_LAST}\n{ERR_1}\n")
        self.assertEqual(
            launcher.failure_message(141, False, digest.text()),
            "Server unreachable: check network, VPN, and host name.\n"
            "Automatic reconnection used its last of 5 attempts: check network and VPN, "
            "then connect again.")


class PasswordUnusableTest(unittest.TestCase):
    def test_classification_table(self):
        table = {
            0: False, 11: False, 131: False, 132: False, 133: False, 135: False, 141: False,
            143: False, 147: False, 151: False, 153: False, 155: False, 157: False,
            134: True, 154: True, 159: True,   # credentials rejected
            148: True, 149: True, 152: True,   # password expired or must change
        }
        for code, expected in table.items():
            with self.subTest(code=code):
                self.assertIs(launcher.password_unusable(code), expected)


class FailureBoxSmokeTest(unittest.TestCase):
    """The inline message on a real dialog; /bin/true stands in for FreeRDP."""

    def setUp(self):
        self.app = launcher.QApplication.instance() or launcher.QApplication([])
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        rdp = Path(tmp.name) / "source.rdp"
        rdp.write_text("full address:s:host.invalid\n", encoding="utf-8")
        self.window = launcher.RdpLauncher(str(rdp))
        self.addCleanup(self.window.deleteLater)
        # Connect with "Remember password" unticked clears the entry: never reach the real wallet
        self.window.passwords.program = str(Path(tmp.name) / "no-secret-tool")

    def test_hidden_shown_on_failure_cleared_on_connect(self):
        w = self.window
        self.assertTrue(w.failure_box.isHidden())

        w.digest.feed(f"{ERR_1}\n")
        w._process_finished(131, launcher.QProcess.ExitStatus.NormalExit)
        self.assertFalse(w.failure_box.isHidden())
        self.assertEqual(w.failure_label.text(), f"Session failed (code 131): see the log\n{ERR_1}")

        w.freerdp = "/bin/true"
        w.user_edit.setText("user")
        w.pass_edit.setText("secret")
        w._connect()
        self.assertTrue(w.failure_box.isHidden())
        self.assertEqual((w.digest.text(), w.digest.carry), ("", ""))
        self.assertTrue(w.process.waitForFinished(5000))
        self.assertTrue(w.failure_box.isHidden())


if __name__ == "__main__":
    unittest.main()
