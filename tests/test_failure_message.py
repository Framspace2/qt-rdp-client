"""Failure message: exit code or signal + attempt output -> inline message text (stdlib unittest, headless)."""

import tempfile
import unittest
from pathlib import Path

from support import launcher

ERR_1 = "[10:00:00:001] [1:2] [ERROR][com.freerdp.core] - [nego_connect]: Failed to connect"
ERR_2 = "[10:00:00:002] [1:2] [ERROR][com.freerdp.core] - [abortConnect]: ERRCONNECT_CONNECT_CANCELLED"
INFO = "[10:00:00:000] [1:2] [INFO][com.freerdp.client.common] - [x]: hello"
DROP = ("[10:00:00:003] [1:2] [INFO][com.freerdp.client.common] - "
        "[client_auto_reconnect_ex]: Network disconnect!")
LOGON = ("[10:00:00:002] [1:2] [INFO][com.freerdp.client.common] - "
         "[client_common_save_session_info]: Logon Info V2 [CONTOSO\\first.last [3]]")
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

    def test_147_hint(self):
        self.assertEqual(launcher.failure_message(147, False, f"{DROP}\n"),
                         "Connection dropped: unstable network or incompatible TLS.")

    def test_lost_series_leads_the_message(self):
        failed = launcher.BROKER_RECONNECT_FAILED
        for code, output, expected in [
            (0, f"{DROP}\n", failed),  # a clean exit still failed the series
            (141, "", f"{failed}\nServer unreachable: check network, VPN, and host name."),
            (131, f"{DROP}\n{ERR_1}\n", f"{failed}\nSession failed (code 131): see the log\n{ERR_1}"),
        ]:
            with self.subTest(code=code):
                self.assertEqual(launcher.failure_message(code, False, output, lost=True), expected)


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
            digest.feed(f"{INFO}\n{CERT_NEW}\n{ERR_1} #{i}\n{DROP}\n")
        self.assertEqual(digest.text(), f"{CERT_NEW}\n{ERR_1} #9999")
        self.assertTrue(digest.network_drop)


class NetworkLostTest(unittest.TestCase):
    KEY = ("contoso", "first.last")

    def digest(self, *lines: str) -> "launcher.AttemptDigest":
        digest = launcher.AttemptDigest()
        digest.reset(self.KEY)
        digest.feed("".join(f"{line}\n" for line in lines))
        return digest

    def test_table(self):
        tagless = "[10:00:00:003] [1:2] [INFO][x] - [other]: Network disconnect!"
        table = [
            # (exit code, crashed, lines, attempts made in the series) -> network lost
            ((147, False, (LOGON, DROP), 0), True),
            ((0, False, (LOGON, DROP), 0), True),
            ((147, False, (LOGON, DROP), 3), True),
            ((147, False, (LOGON,), 0), False),
            ((147, False, (LOGON, tagless), 0), False),
            ((147, False, (DROP,), 0), False),
            ((141, False, (), 0), False),
            ((141, False, (), 1), True),
            ((139, False, (), 2), True),
            ((140, False, (), 1), True),
            ((147, False, (), 1), True),
            ((0, False, (DROP,), 1), True),
            ((131, False, (), 1), False),
            ((145, False, (), 1), False),
            ((2, False, (), 1), False),
            ((134, False, (LOGON, DROP), 0), False),
            ((148, False, (DROP,), 1), False),
            ((147, True, (LOGON, DROP), 0), False),
            ((9, True, (), 1), False),
        ]
        for (code, crashed, lines, attempts), expected in table:
            with self.subTest(code=code, crashed=crashed, lines=lines, attempts=attempts):
                self.assertIs(launcher.network_lost(code, crashed, self.digest(*lines), attempts), expected)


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
