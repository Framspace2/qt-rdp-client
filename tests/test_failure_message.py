"""Failure message: exit code or signal + attempt output -> inline message text (stdlib unittest, headless)."""

import tempfile
import unittest
from unittest import mock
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
SSL_ONLY = ("[10:00:00:001] [1:2] [WARN][com.freerdp.core.nego] - [nego_process_negotiation_failure]: "
            "Error: SSL_NOT_ALLOWED_BY_SERVER")
TLS_147 = "Connection dropped: unstable network or incompatible TLS."
WEAK_CHANNEL = ("The target server only accepts standard RDP security (weak channel): "
                "this can only be fixed on the server side.")
REDIRECT = ("[10:00:00:002] [1:2] [INFO][com.freerdp.core.rdp] - "
            "[rdp_redirection_apply_settings]: TargetNetAddresses[0]=10.0.0.5")
OTHER_CONNECTION = ("[10:00:00:005] [1:2] [INFO][com.freerdp.core] - "
                    "[rdp_recv_set_error_info_data_pdu]: ERRINFO_DISCONNECTED_BY_OTHER_CONNECTION (0x00000005)")
IDLE_TIMEOUT = "[10:00:00:005] [1:2] [INFO][com.freerdp.core] - [rdp_recv_set_error_info_data_pdu]: ERRINFO_IDLE_TIMEOUT (0x00000003)"
LOGON_TIMEOUT = "[10:00:00:005] [1:2] [INFO][com.freerdp.core] - [rdp_recv_set_error_info_data_pdu]: ERRINFO_LOGON_TIMEOUT (0x00000004)"
EXIT_132 = "Authentication failed: check username, domain, and password; the log shows the reason."
CRED_154 = ("Credentials rejected: check username, domain, and password. "
            "Do not keep retrying, the account may get locked.")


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

    def test_dropped_series_is_only_the_lead(self):
        # The weak-channel note fires on every session to that host, and the lead already says
        # the connection was lost
        self.assertEqual(launcher.failure_message(147, False, f"{SSL_ONLY}\n{DROP}\n", lost=True),
                         launcher.BROKER_RECONNECT_FAILED)

    def test_lost_series_keeps_other_hints_without_weak_channel_note(self):
        self.assertEqual(launcher.failure_message(141, False, f"{SSL_ONLY}\n", lost=True),
                         f"{launcher.BROKER_RECONNECT_FAILED}\n"
                         "Server unreachable: check network, VPN, and host name.")

    def test_drop_after_logon_says_so(self):
        self.assertEqual(launcher.failure_message(147, False, f"{SSL_ONLY}\n{LOGON}\n", logged_on=True),
                         "Session dropped after logon: the network connection was lost.")

    def test_drop_before_logon_keeps_todays_hints(self):
        self.assertEqual(launcher.failure_message(147, False, f"{SSL_ONLY}\n{DROP}\n"),
                         f"{TLS_147}\n{WEAK_CHANNEL}")

    def test_errinfo_hints(self):
        for line, hint in [
            (OTHER_CONNECTION, "Another connection to the same account took over the session."),
            (IDLE_TIMEOUT, "The server ended the session after its idle time limit."),
            (LOGON_TIMEOUT, "The server ended the session at its session time limit."),
        ]:
            with self.subTest(line=line):
                self.assertEqual(launcher.failure_message(131, False, f"{line}\n{ERR_1}\n"), hint)
                self.assertEqual(launcher.failure_message(131, False, f"{line}\n{line}\n"), hint)

    def test_upn_hint_needs_all_three_conditions(self):
        upn = launcher.UPN_HINT
        table = [
            # exit, crashed, output, user, expected
            (132, False, f"{REDIRECT}\n", "first.last@contoso.com",
             f"{EXIT_132}\n{upn}"),
            (154, False, f"{REDIRECT}\n", "first.last@contoso.com", f"{CRED_154}\n{upn}"),
            (134, False, f"{REDIRECT}\n", "first.last@contoso.com", f"{CRED_154}\n{upn}"),
            (159, False, f"{REDIRECT}\n", "first.last@contoso.com", f"{CRED_154}\n{upn}"),
            (154, False, f"{REDIRECT}\n", "CONTOSO\\first.last", CRED_154),   # no @
            (154, False, f"{REDIRECT}\n", "first.last", CRED_154),            # no @
            (154, False, f"{INFO}\n", "first.last@contoso.com", CRED_154),    # no redirect
            (131, False, f"{REDIRECT}\n", "first.last@contoso.com",
             "Session failed (code 131): see the log"),                       # other exit code
            (154, True, f"{REDIRECT}\n", "first.last@contoso.com",
             "Session terminated by signal 154: see the log"),                # signal
            (0, False, f"{REDIRECT}\n", "first.last@contoso.com", None),     # clean exit
        ]
        for code, crashed, output, user, expected in table:
            with self.subTest(code=code, crashed=crashed, user=user, redirect=REDIRECT in output):
                self.assertEqual(launcher.failure_message(code, crashed, output, user=user), expected)

    def test_upn_hint_predicate(self):
        upn = "first.last@contoso.com"
        table = [
            (132, False, f"{REDIRECT}\n", upn, True),
            (154, False, f"{REDIRECT}\n", upn, True),
            (134, False, f"{REDIRECT}\n", upn, True),
            (159, False, f"{REDIRECT}\n", upn, True),
            (154, False, f"{REDIRECT}\n", "CONTOSO\\first.last", False),
            (154, False, f"{INFO}\n", upn, False),
            (131, False, f"{REDIRECT}\n", upn, False),
            (154, True, f"{REDIRECT}\n", upn, False),
            (0, False, f"{REDIRECT}\n", upn, False),
        ]
        for code, crashed, output, user, expected in table:
            with self.subTest(code=code, crashed=crashed, user=user, redirect=REDIRECT in output):
                self.assertIs(launcher.upn_hint_fires(code, crashed, output, user), expected)
        self.assertEqual(launcher.UPN_AFTER_REDIRECT, "UPN_AFTER_REDIRECT")

    def test_upn_hint_wording_names_domain_user_and_domain_field(self):
        message = launcher.failure_message(154, False, f"{REDIRECT}\n", user="a@contoso.com")
        self.assertIn("DOMAIN\\user", message)
        self.assertIn("Domain field", message)

    def test_upn_hint_needs_the_account_argument(self):
        self.assertEqual(launcher.failure_message(154, False, f"{REDIRECT}\n"), CRED_154)

    def test_upn_hint_follows_the_log_hints(self):
        self.assertEqual(
            launcher.failure_message(132, False, f"{REDIRECT}\n{IDLE_TIMEOUT}\n", user="a@contoso.com"),
            f"{EXIT_132}\nThe server ended the session after its idle time limit.\n"
            f"{launcher.UPN_HINT}")


class AttemptDigestTest(unittest.TestCase):
    def test_lines_split_across_reads_are_detected(self):
        digest = launcher.AttemptDigest()
        self.assertEqual(digest.feed(f"{INFO}\n{CERT_NEW[:30]}", "stdout"), [])
        self.assertEqual(digest.feed(f"{CERT_NEW[30:]}\n", "stdout"),
                         ["No certificate stored, automatically accepting"])
        self.assertEqual(digest.feed(ERR_1[:20], "stderr"), [])
        self.assertEqual(digest.feed(f"{ERR_1[20:]}\n", "stderr"), [])
        self.assertEqual(digest.text(), f"{CERT_NEW}\n{ERR_1}")

    def test_stdout_line_cut_by_stderr_lines_is_detected(self):
        # FreeRDP writes INFO to block-buffered stdout and ERROR to unbuffered stderr: a stdout
        # line can be cut at a flush with whole stderr lines arriving between the halves
        for line, seen in [(LOGON, lambda d: d.logon_confirmed), (DROP, lambda d: d.network_drop)]:
            with self.subTest(line=line):
                digest = launcher.AttemptDigest()
                digest.reset(("contoso", "first.last"))
                digest.feed(f"{INFO}\n{line[:40]}", "stdout")
                digest.feed(f"{ERR_1}\n", "stderr")
                digest.feed(f"{line[40:]}\n", "stdout")
                self.assertTrue(seen(digest))
                self.assertEqual(digest.text(), ERR_1)

    def test_partial_trailing_line_taken_at_finish(self):
        digest = launcher.AttemptDigest()
        digest.reset(("contoso", "first.last"))
        digest.feed(f"{INFO}\n{LOGON}", "stdout")
        digest.feed(f"{CERT_NEW}\n{ERR_2}", "stderr")
        self.assertEqual((digest.text(), digest.logon_confirmed), (CERT_NEW, False))
        self.assertEqual(digest.finish(), [])
        self.assertEqual((digest.text(), digest.logon_confirmed), (f"{CERT_NEW}\n{ERR_2}", True))
        self.assertEqual(digest.finish(), [])

    def test_broker_redirect_line_is_kept_for_the_failure_message(self):
        digest = launcher.AttemptDigest()
        digest.feed(f"{INFO}\n{REDIRECT}\n{REDIRECT}\n", "stdout")
        self.assertEqual(digest.text(), REDIRECT)

    def test_marker_reported_once(self):
        digest = launcher.AttemptDigest()
        self.assertEqual(digest.feed(f"{CERT_NEW}\n", "stdout"), ["No certificate stored, automatically accepting"])
        self.assertEqual(digest.feed(f"{CERT_NEW}\n", "stderr"), [])

    def test_bounded_for_many_lines(self):
        digest = launcher.AttemptDigest()
        for i in range(10000):
            digest.feed(f"{INFO}\n{CERT_NEW}\n{DROP}\n", "stdout")
            digest.feed(f"{ERR_1} #{i}\n", "stderr")
        self.assertEqual(digest.text(), f"{CERT_NEW}\n{ERR_1} #9999")
        self.assertTrue(digest.network_drop)


class NetworkLostTest(unittest.TestCase):
    KEY = ("contoso", "first.last")

    def digest(self, *lines: str) -> "launcher.AttemptDigest":
        digest = launcher.AttemptDigest()
        digest.reset(self.KEY)
        digest.feed("".join(f"{line}\n" for line in lines), "stdout")
        return digest

    def test_table(self):
        tagless = "[10:00:00:003] [1:2] [INFO][x] - [other]: Network disconnect!"
        table = [
            # (exit code, crashed, lines, attempts made in the series) -> network lost
            ((147, False, (LOGON, DROP), 0), True),
            ((0, False, (LOGON, DROP), 0), False),  # a clean exit is never a drop (#26)
            ((147, False, (LOGON, DROP), 3), True),
            ((147, False, (LOGON,), 0), False),
            ((147, False, (LOGON, tagless), 0), False),
            ((147, False, (DROP,), 0), False),
            ((141, False, (), 0), False),
            ((141, False, (), 1), True),
            ((139, False, (), 2), True),
            ((140, False, (), 1), True),
            ((147, False, (), 1), True),
            ((0, False, (DROP,), 1), False),
            ((131, False, (), 1), False),
            ((145, False, (), 1), False),
            ((145, False, (LOGON, DROP), 0), False),  # Right Shift+D logs the drop line too (#26)
            ((145, False, (DROP,), 1), False),
            ((1, False, (LOGON, DROP), 0), False),
            ((2, False, (LOGON, DROP), 0), False),
            ((11, False, (DROP,), 1), False),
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
        launcher.syslog.syslog.reset_mock()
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

        w.digest.feed(f"{ERR_1}\n", "stderr")
        w._process_finished(131, launcher.QProcess.ExitStatus.NormalExit)
        self.assertFalse(w.failure_box.isHidden())
        self.assertEqual(w.failure_label.text(), f"Session failed (code 131): see the log\n{ERR_1}")

        w.freerdp = "/bin/true"
        w.user_edit.setText("user")
        w.pass_edit.setText("secret")
        w._connect()
        self.assertTrue(w.failure_box.isHidden())
        self.assertEqual((w.digest.text(), w.digest.finish(), w.digest.text()), ("", [], ""))
        self.assertTrue(w.process.waitForFinished(5000))
        self.assertTrue(w.failure_box.isHidden())

    def test_147_log_note_matches_message_before_and_after_logon(self):
        # #33: after a Logon confirmation the exit-147 NOTE uses the inline after-logon wording
        for output, note in [(f"{DROP}\n", TLS_147),
                             (f"{LOGON}\n{DROP}\n", "Session dropped after logon: the network connection was lost.")]:
            with self.subTest(logged_on=LOGON in output):
                w = self.window
                w.log_view.clear()
                w.digest.reset(("CONTOSO", "first.last"))
                w.digest.feed(output, "stderr")
                w._process_finished(147, launcher.QProcess.ExitStatus.NormalExit)
                self.assertEqual(w.failure_label.text(), note)
                notes = [line for line in w.log_view.toPlainText().splitlines() if line.startswith("NOTE:")]
                self.assertEqual(notes, [f"NOTE: {note}"])


class JournalEntryTest(unittest.TestCase):
    """ADR-0011: one attempt's outcome -> (syslog priority, line), markers only."""

    def test_table(self):
        info, warning = launcher.syslog.LOG_INFO, launcher.syslog.LOG_WARNING
        table = [
            ((0, False, [], []), info, "exit=0 errors=- hints=[]"),
            ((145, False, [], []), info, "exit=145 errors=- hints=[]"),
            ((131, False, [], []), warning, "exit=131 errors=- hints=[]"),
            ((9, True, [], []), warning, "signal=9 errors=- hints=[]"),
            # A signal number equal to a clean code is still not a Clean exit
            ((0, True, [], []), warning, "signal=0 errors=- hints=[]"),
            ((None, False, [], []), warning, "start=failed errors=- hints=[]"),
            # Markers can contain spaces and commas: hints= runs to the end of the line
            ((132, False, [], ["No certificate stored, automatically accepting"]), warning,
             'exit=132 errors=- hints=["No certificate stored, automatically accepting"]'),
            ((132, False, ["ERRCONNECT_LOGON_FAILURE", "ERRINFO_IDLE_TIMEOUT"],
              ["ERRINFO_IDLE_TIMEOUT", launcher.UPN_AFTER_REDIRECT]), warning,
             'exit=132 errors=ERRCONNECT_LOGON_FAILURE,ERRINFO_IDLE_TIMEOUT '
             'hints=["ERRINFO_IDLE_TIMEOUT","UPN_AFTER_REDIRECT"]'),
        ]
        for args, priority, line in table:
            with self.subTest(args=args):
                self.assertEqual(launcher.journal_entry(*args), (priority, line))

    def test_digest_collects_error_names_from_full_output_in_first_appearance_order(self):
        digest = launcher.AttemptDigest()
        digest.feed("[ERROR][x] - ERRCONNECT_LOGON_FAILURE\n"
                    "[INFO][x] - ERRINFO_RPC_INITIATED_DISCONNECT (0x1)\n"
                    "[INFO][x] - ERRCONNECT_LOGON_FAILURE again\n"
                    "[ERROR][x] - ERRCONNECT_CONNECT_CANCELLED\n", "stdout")
        digest.feed("ERRINFO_IDLE_TIMEOUT", "stderr")
        digest.finish()
        self.assertEqual([*digest.error_names], [
            "ERRCONNECT_LOGON_FAILURE", "ERRINFO_RPC_INITIATED_DISCONNECT",
            "ERRCONNECT_CONNECT_CANCELLED", "ERRINFO_IDLE_TIMEOUT"])
        digest.reset()
        self.assertEqual([*digest.error_names], [])


class OpenJournalTest(unittest.TestCase):
    def test_tag_is_rdp_launcher(self):
        with mock.patch.object(launcher.syslog, "openlog") as openlog:
            launcher.open_journal()
        openlog.assert_called_once_with("rdp-launcher")

    def test_main_opens_the_journal_before_the_application(self):
        calls = mock.Mock()
        with mock.patch.object(launcher, "open_journal", calls.open_journal), \
                mock.patch.object(launcher, "QApplication", calls.QApplication), \
                mock.patch.object(launcher, "RdpLauncher", calls.RdpLauncher), \
                mock.patch.object(launcher.sys, "argv", ["rdp-launcher"]), \
                mock.patch.object(launcher.sys, "exit", calls.exit):
            launcher.main()
        names = [name for name, *_ in calls.mock_calls]
        self.assertEqual(names.count("open_journal"), 1, names)
        self.assertLess(names.index("open_journal"), names.index("QApplication"))


if __name__ == "__main__":
    unittest.main()
