#!/usr/bin/env python3
"""
RDP Quick Launcher — Qt GUI to launch RDP connections with FreeRDP 3.

Select a .rdp file, enter username and password, and sdl-freerdp3 starts.

Dependencies (Arch / CachyOS):
    sudo pacman -S pyside6 freerdp libsecret
(or python-pyqt6 instead of pyside6)

Usage:
    python3 rdp-launcher.py [file.rdp]
"""

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import syslog
import tempfile
from pathlib import Path
from typing import NamedTuple
from urllib.parse import quote

try:
    from PySide6.QtCore import QProcess, QProcessEnvironment, QSettings, Qt, QTimer
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import (
        QApplication, QCheckBox, QDialog, QFileDialog, QFormLayout, QFrame, QGroupBox,
        QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
        QPushButton, QSpinBox, QStyle, QVBoxLayout,
    )
except ImportError:
    try:
        from PyQt6.QtCore import QProcess, QProcessEnvironment, QSettings, Qt, QTimer
        from PyQt6.QtGui import QIcon
        from PyQt6.QtWidgets import (
            QApplication, QCheckBox, QDialog, QFileDialog, QFormLayout, QFrame, QGroupBox,
            QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
            QPushButton, QSpinBox, QStyle, QVBoxLayout,
        )
    except ImportError:
        sys.exit("Error: PySide6 or PyQt6 is required.\nInstall with:  sudo pacman -S pyside6")


APP_NAME = "rdp-launcher"

# Broker reconnect (ADR-0009): FreeRDP auto-reconnect is off; the launcher repeats the Connect
BROKER_RECONNECT_ATTEMPTS = 3
BROKER_RECONNECT_DELAY_MS = 5000
# client_auto_reconnect_ex logs it at INFO when the transport drops, even with auto-reconnect off
NETWORK_DROP = "[client_auto_reconnect_ex]: Network disconnect!"
# Exits of an attempt that still finds no network: server unreachable, transport failed
NETWORK_FAILURES = (139, 140, 141, 147)

# sdl-freerdp3 3.33.1 exit codes (client/SDL/SDL3/sdl_utils.hpp, sdl::error::EXIT_CODE) that
# deserve an explanation. 131 is the catch-all for every unmapped error (licensing, server
# disconnects, NTLM blocked, ...): it stays unhinted so the message shows the [ERROR] line.
# 18-24 are command-line parser errors (-1006..-1000) returned from main().
CREDENTIALS_REJECTED = (134, 154, 159)
PASSWORD_EXPIRED = (148, 149, 152)
_ARGS = "Invalid FreeRDP arguments: see the log."
_NET = "Server unreachable: check network, VPN, and host name."
_CRED = ("Credentials rejected: check username, domain, and password. "
         "Do not keep retrying, the account may get locked.")
_DENIED = "Account disabled, expired, or not authorized: contact IT."
_EXPIRED = "Password expired or must be changed: change it from a Windows PC or ask IT."
EXIT_HINTS = {
    **dict.fromkeys(range(18, 25), _ARGS),
    **dict.fromkeys((139, 140, 141), _NET),
    **dict.fromkeys(CREDENTIALS_REJECTED, _CRED),
    **dict.fromkeys(PASSWORD_EXPIRED, _EXPIRED),
    **dict.fromkeys((151, 155, 156, 157, 158), _DENIED),
    132: "Authentication failed: check username, domain, and password; the log shows the reason.",
    133: "The server rejected the proposed security protocols.",
    135: "Account locked: contact IT.",
    143: "TLS handshake failed or the server certificate changed. If the change is "
         "expected, delete its file in ~/.config/freerdp/server/ and reconnect.",
    147: "Connection dropped: unstable network or incompatible TLS.",
}
# Exit 147 once the Logon confirmation was seen: the session was up, so TLS is not the cause
DROPPED_AFTER_LOGON = "Session dropped after logon: the network connection was lost."
# Endings sdl-freerdp3 itself does not treat as errors (sdl_client_cleanup in
# client/SDL/SDL3/sdl_context.cpp): disconnect, logoff, logoff by user, connection cancelled
CLEAN_EXITS = (0, 1, 2, 11, 145)

# Fragments of sdl-freerdp3 output (default log level INFO) -> note for the user
LOG_HINTS = {
    "LB_PASSWORD_IS_PK_ENCRYPTED":
        "the broker sent RDSTLS credentials, automatic login will fail "
        "(check that -multitransport has not been removed).",
    "SSL_NOT_ALLOWED_BY_SERVER":
        "the target server only accepts standard RDP security "
        "(weak channel): this can only be fixed on the server side.",
    "No certificate stored, automatically accepting":
        "first connection to this server: certificate stored. The "
        "\"HOST IDENTIFICATION\" warnings in the log are expected this time only.",
    "[CommandLineParseArgumentsA]: Failed at index":
        "FreeRDP could not parse an argument: check \"Extra arguments\".",
    "ERRINFO_DISCONNECTED_BY_OTHER_CONNECTION":
        "another connection to the same account took over the session.",
    "ERRINFO_IDLE_TIMEOUT":
        "the server ended the session after its idle time limit.",
    "ERRINFO_LOGON_TIMEOUT":
        "the server ended the session at its session time limit.",
}
BROKER_REDIRECT = "TargetNetAddresses"
ERROR_NAME = re.compile(r"\bERR(?:CONNECT|INFO)_[A-Z0-9_]+")
# UPN hint (#36): no log line identifies this failure, so failure_message adds it from the Connect
# account, a broker redirect in the output, and the exit code.
UPN_AFTER_REDIRECT = "UPN_AFTER_REDIRECT"
UPN_HINT = ("The user name is a user@domain name, which the target server behind the broker "
            "may not accept: use DOMAIN\\user, or the bare user name with the Domain field.")
BROKER_RECONNECT_FAILED = (f"Connection lost: {BROKER_RECONNECT_ATTEMPTS} automatic reconnections "
                           "failed. Check network and VPN, then connect again.")
# Logon confirmation (ADR-0008): client_common_save_session_info logs `Logon Info V1 [DOMAIN\user [id]]`
# (or V2) when a Windows user session logs on; its function tag is required, and malformed data
# such as `<INVALID DATA>` does not match
LOGON_INFO = re.compile(r"\[client_common_save_session_info\]: Logon Info V[12] \[(.*) \[\d+\]\]$")
SAVED_PASSWORD_PLACEHOLDER = "Saved password — leave empty to use it"


def find_freerdp() -> str | None:
    """Find sdl-freerdp3: /args-from is needed to keep the password out of `ps`."""
    path = shutil.which("sdl-freerdp3")
    if not path:
        return None
    out = subprocess.run([path, "--version"], capture_output=True, text=True)
    match = re.search(r"version (\d+)", out.stdout + out.stderr)
    return path if match and int(match[1]) >= 3 else None


def freerdp_command(freerdp: str, stdbuf: str | None) -> tuple[str, list[str]]:
    """Program and arguments that start FreeRDP. WLog writes INFO lines to stdout, which is
    block-buffered on a pipe; through `stdbuf -oL` it is line-buffered, so the Logon confirmation
    reaches the launcher when FreeRDP logs it, not when FreeRDP exits (ADR-0008, #32)."""
    args = ["/args-from:env:FREERDP_ARGS"]
    return (stdbuf, ["-oL", freerdp, *args]) if stdbuf else (freerdp, args)


def read_rdp_lines(path: Path) -> list[str]:
    """Non-empty lines of a .rdp file: UTF-16 if there is a BOM (mstsc), UTF-8 otherwise."""
    raw = path.read_bytes()
    encoding = "utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
    text = raw.decode(encoding, errors="replace")
    return [line.strip() for line in text.splitlines() if line.strip()]


def rdp_key(line: str) -> str:
    return line.split(":", 1)[0].strip().lower()


def parse_rdp_file(path: Path) -> dict[str, str]:
    """Keys of the .rdp file as a dictionary (line format: key:type:value)."""
    return {rdp_key(line): line.split(":", 2)[2].strip()
            for line in read_rdp_lines(path) if line.count(":") >= 2}


def session_overrides(*, fullscreen: bool, clipboard: bool, drives: bool, media: bool,
                      multimon: bool, dynamic: bool) -> dict[str, str]:
    """Keys of the .rdp that the GUI imposes, whatever the file says."""
    overrides = {
        # With value 0 FreeRDP skips certificate verification entirely
        "authentication level": "i:2",
        # FreeRDP would reconnect to the target server, which only accepts sessions through the
        # broker: the launcher reconnects instead (ADR-0009)
        "autoreconnection enabled": "i:0",
        "screen mode id": f"i:{2 if fullscreen else 1}",
        "redirectclipboard": f"i:{int(clipboard)}",
        "use multimon": f"i:{int(multimon)}",
        "dynamic resolution": f"i:{int(dynamic)}",
    }
    if not drives:
        overrides |= {"redirectdrives": "i:0", "drivestoredirect": "s:"}
    if not media:
        overrides |= {"audiocapturemode": "i:0", "camerastoredirect": "s:"}
    return overrides


def log_hint_markers(text: str) -> list[str]:
    """LOG_HINTS markers found in text: the one matcher for log-pane notes and failure messages."""
    return [marker for marker in LOG_HINTS if marker in text]


def logon_confirmed(line: str, key: tuple[str, str]) -> bool:
    """True when line is a Logon confirmation for the account key (ADR-0008): the logged-on
    username matches case-insensitively, the domain is not compared, user@domain.tld compares
    the part before @."""
    match = LOGON_INFO.search(line.strip())
    if not match:
        return False
    logged_on = match[1].rpartition("\\")[2].strip().lower()
    expected = key[1].partition("@")[0]
    return bool(expected) and logged_on == expected


class AttemptDigest:
    """Bounded digest of one attempt's output, built from complete lines across reads.

    Keeps the first line of each log-hint marker, the ERRCONNECT_*/ERRINFO_* names in first-seen
    order (ADR-0011) and the last [ERROR] line, and whether a Logon
    confirmation for logon_key and a network drop were seen. FreeRDP writes INFO and below to
    stdout (block-buffered on a pipe) and WARN and above to stderr (unbuffered), so a stdout line
    can be cut at a flush with stderr lines in between: each channel keeps its partial trailing
    line in its own carry buffer until its next read.
    """

    CHANNELS = ("stdout", "stderr")

    def __init__(self):
        self.reset()

    def reset(self, logon_key: tuple[str, str] | None = None):
        self.logon_key = logon_key
        self.logon_confirmed = False
        self.carry = dict.fromkeys(self.CHANNELS, "")
        self.hint_lines: dict[str, str] = {}
        self.last_error = ""
        self.redirect_line = ""
        self.network_drop = False
        self.error_names: dict[str, None] = {}

    def feed(self, chunk: str, channel: str) -> list[str]:
        """Add a read of one output channel (one of CHANNELS); returns the log-hint markers seen
        for the first time."""
        *lines, self.carry[channel] = (self.carry[channel] + chunk).split("\n")
        return [marker for line in lines for marker in self._take(line)]

    def finish(self) -> list[str]:
        """Take every channel's partial trailing line as complete (the process ended); returns
        new markers."""
        lines = [line for line in self.carry.values() if line]
        self.carry = dict.fromkeys(self.CHANNELS, "")
        return [marker for line in lines for marker in self._take(line)]

    def _take(self, line: str) -> list[str]:
        line = line.strip()
        new = [marker for marker in log_hint_markers(line) if marker not in self.hint_lines]
        self.hint_lines |= dict.fromkeys(new, line)
        self.error_names |= dict.fromkeys(ERROR_NAME.findall(line))
        if "[ERROR]" in line:
            self.last_error = line
        if NETWORK_DROP in line:
            self.network_drop = True
        if BROKER_REDIRECT in line and not self.redirect_line:
            self.redirect_line = line
        if self.logon_key and logon_confirmed(line, self.logon_key):
            self.logon_confirmed = True
        return new

    def text(self) -> str:
        return "\n".join(line for line in (*self.hint_lines.values(), self.redirect_line, self.last_error) if line)


def upn_hint_fires(exit_code: int, crashed: bool, output: str, user: str) -> bool:
    """True when the UPN hint (UPN_AFTER_REDIRECT) applies: a user@domain name, a broker redirect in
    the output, and exit 132 or a credentials-rejected code."""
    return ("@" in user and BROKER_REDIRECT in output and not crashed
            and exit_code in (132, *CREDENTIALS_REJECTED))


def journal_entry(exit_code: int | None, crashed: bool, errors: list[str],
                  hints: list[str]) -> tuple[int, str]:
    """(syslog priority, line) for one finished attempt (ADR-0011): markers only, never the host,
    the account, arguments, environment or raw log lines. exit_code None: FreeRDP failed to start.
    Info priority for a Clean exit, warning for anything else.

    hints are the log-hint markers whose NOTE fired in the log pane during the attempt (not only
    those in the inline message), plus UPN_AFTER_REDIRECT when upn_hint_fires; exit hints are
    covered by the exit code. hints= is always the last field and runs to the end of the line,
    because markers can contain spaces and commas, so a reader must not split it on spaces."""
    if exit_code is None:
        outcome = "start=failed"
    else:
        outcome = f"signal={exit_code}" if crashed else f"exit={exit_code}"
    clean = not crashed and exit_code in CLEAN_EXITS
    # hints= stays last and runs to the end of the line: markers can contain spaces and commas
    line = (f"{outcome} errors={','.join(errors) or '-'} "
            f"hints={json.dumps(hints, separators=(',', ':'))}")
    return (syslog.LOG_INFO if clean else syslog.LOG_WARNING), line


def failure_message(exit_code: int, crashed: bool, output: str, lost: bool = False, *,
                    logged_on: bool = False, user: str = "") -> str | None:
    """Inline message for a finished attempt (exit code or signal, its output); None if it did not
    fail. lost: the attempt ended a broker reconnect series that ran out of attempts (ADR-0009),
    which leads the message even after a clean exit. logged_on: the attempt had a Logon
    confirmation. After logon (lost or logged_on) the weak-channel note is left out, since it
    fires on successful sessions too, and exit 147 says the session dropped (logged_on) or
    nothing beyond the lead (lost) instead of its startup hint; other hints are unchanged.
    user: the Connect account's username; with a broker redirect in the output and exit 132 or a
    credentials-rejected code, a user@domain name adds the UPN hint last."""
    lead = [BROKER_RECONNECT_FAILED] if lost else []
    if not crashed and exit_code in CLEAN_EXITS:
        return "\n".join(lead) or None
    after_logon = lost or logged_on
    dropped = not crashed and exit_code == 147 and after_logon
    if dropped:
        hints = [] if lost else [DROPPED_AFTER_LOGON]
    else:
        hints = [EXIT_HINTS[exit_code]] if not crashed and exit_code in EXIT_HINTS else []
    hints += [LOG_HINTS[marker] for marker in log_hint_markers(output)
              if not (after_logon and marker == "SSL_NOT_ALLOWED_BY_SERVER")]
    hints = [hint[0].upper() + hint[1:] for hint in hints]
    if upn_hint_fires(exit_code, crashed, output, user):
        hints.append(UPN_HINT)
    if hints or dropped:
        return "\n".join(lead + hints)
    what = f"Session terminated by signal {exit_code}" if crashed else f"Session failed (code {exit_code})"
    errors = [line.strip() for line in output.splitlines() if "[ERROR]" in line]
    return "\n".join([*lead, f"{what}: see the log", *errors[-1:]])


def network_lost(exit_code: int, crashed: bool, digest: AttemptDigest, attempts: int) -> bool:
    """True when a finished attempt lost the network (ADR-0009): a session with a Logon
    confirmation dropped, or a broker reconnect (attempts made so far in the series) found no network.
    A clean exit never counts, even with the Network disconnect line: Right Shift+D logs it too (#26)."""
    if crashed or password_unusable(exit_code) or exit_code in CLEAN_EXITS:
        return False
    if digest.logon_confirmed:
        return digest.network_drop
    return attempts > 0 and (digest.network_drop or exit_code in NETWORK_FAILURES)


def password_unusable(exit_code: int) -> bool:
    """True when the password cannot be used: rejected by the server or expired (exit code of a normal exit)."""
    return exit_code in CREDENTIALS_REJECTED + PASSWORD_EXPIRED


def account_key(user: str, domain: str) -> tuple[str, str]:
    """Saved password key (ADR-0004): (domain, username) lowercased, split the way FreeRDP reads /u."""
    user, domain = user.strip(), domain.strip()
    if "\\" in user:
        domain, _, user = user.partition("\\")
    elif "@" in user:
        # user@domain.tld is a whole account name with no separate domain
        domain = ""
    return domain.strip().lower(), user.strip().lower()


def account_name(key: tuple[str, str]) -> str:
    """The account key as `domain\\user`, or `user` when the domain is empty."""
    return f"{key[0]}\\{key[1]}" if key[0] else key[1]


def saved_flag_setting(key: tuple[str, str]) -> str:
    """QSettings key of the non-secret Saved password flag (#24); quoted, because QSettings
    reads `\\` and `/` in a key as group separators."""
    return f"saved_password/{quote(account_name(key), safe='')}"


class PasswordStore:
    """Saved passwords in the Secret Service through secret-tool (ADR-0005).

    Every call is asynchronous (QProcess signals): an unlock prompt never blocks the GUI.
    Calls run one at a time in call order, so a clear never overtakes the store before it.
    The password travels only on secret-tool's stdin (store) or stdout (lookup).
    """

    program = "secret-tool"

    def __init__(self, parent, log):
        self.parent = parent
        self.log = log
        # Running processes stay referenced here until they end, or Python would collect them
        self.running: set[QProcess] = set()
        self.queue: list[tuple[list[str], object, bytes]] = []
        self.current: list[str] | None = None

    @staticmethod
    def _attributes(key: tuple[str, str]) -> list[str]:
        # Same attributes for every call: store then replaces the entry instead of adding one
        return ["application", APP_NAME, "domain", key[0], "username", key[1]]

    def lookup(self, key: tuple[str, str], callback):
        """callback(password) with the saved password, or None when there is none or the read failed."""
        def done(ok: bool, out: bytes):
            password = out.decode(errors="replace").removesuffix("\n") if ok else ""
            callback(password or None)
        self._run(["lookup", *self._attributes(key)], done)

    def store(self, key: tuple[str, str], password: str, on_success=None):
        """on_success() runs only when secret-tool stored the entry."""
        self._run(["store", "--label", f"{APP_NAME}: {account_name(key)}", *self._attributes(key)],
                  self._logged("store", on_success), password.encode())

    def clear(self, key: tuple[str, str], on_success=None):
        """on_success() runs only when secret-tool cleared the entry."""
        self._run(["clear", *self._attributes(key)], self._logged("delete", on_success))

    def _logged(self, what: str, on_success=None):
        def done(ok: bool, _out: bytes):
            if not ok:
                self.log(f"WARNING: could not {what} the saved password ({self.program} failed).")
            elif on_success:
                on_success()
        return done

    def writing(self) -> bool:
        """True while a store or clear is running or queued (a lookup loses nothing when dropped)."""
        pending = [args for args, _done, _stdin in self.queue] + [self.current]
        return any(args and args[0] != "lookup" for args in pending)

    def _run(self, args: list[str], done, stdin: bytes = b""):
        self.queue.append((args, done, stdin))
        self._start_next()

    def _start_next(self):
        if self.running or not self.queue:
            return
        args, done, stdin = self.queue.pop(0)
        self.current = args
        proc = QProcess(self.parent)
        self.running.add(proc)

        def end(ok: bool):
            if proc not in self.running:
                return
            self.running.discard(proc)
            self.current = None
            out = bytes(proc.readAllStandardOutput()) if ok else b""
            proc.deleteLater()
            try:
                done(ok, out)
            finally:
                self._start_next()

        proc.finished.connect(lambda code, status: end(
            status == QProcess.ExitStatus.NormalExit and code == 0))

        def process_error(error):
            if error == QProcess.ProcessError.FailedToStart:
                end(False)

        proc.errorOccurred.connect(process_error)
        proc.start(self.program, args)
        # Written before start completes: QProcess buffers it; no trailing newline, then EOF
        if stdin:
            proc.write(stdin)
        proc.closeWriteChannel()


def write_session_rdp(source: Path, overrides: dict[str, str]) -> Path:
    """Private copy of the .rdp with the keys chosen in the GUI (0600, in XDG_RUNTIME_DIR)."""
    lines = [line for line in read_rdp_lines(source) if rdp_key(line) not in overrides]
    lines += [f"{key}:{value}" for key, value in overrides.items()]
    fd, name = tempfile.mkstemp(prefix="rdp-launcher-", suffix=".rdp",
                                dir=os.environ.get("XDG_RUNTIME_DIR"))
    with os.fdopen(fd, "w", encoding="utf-8") as tmp:
        tmp.write("\n".join(lines) + "\n")
    return Path(name)


class BrokerReconnect(NamedTuple):
    """What a broker reconnect relaunches: the attempt's Connect captures, kept for the series."""
    rdp_file: Path
    user: str
    domain: str
    key: tuple[str, str] | None
    password: str


class RdpLauncher(QDialog):
    def __init__(self, initial_file: str | None = None):
        super().__init__()
        self.setWindowTitle("RDP Quick Launcher")
        self.setWindowIcon(QIcon.fromTheme("krdc"))
        self.setMinimumWidth(480)

        self.settings = QSettings(APP_NAME, APP_NAME)
        self.params: dict[str, str] = {}
        self.session_rdp: Path | None = None
        self.digest = AttemptDigest()
        self.freerdp = find_freerdp()
        self.passwords = PasswordStore(self, self._log)
        # Account of the running session, captured at Connect (the fields may change meanwhile),
        # and the typed password to save on a Logon confirmation; both dropped in _cleanup
        self.session_key: tuple[str, str] | None = None
        self.session_password: str | None = None
        self._closed = False  # a lookup that ends after the window closed must not launch
        self.launch_cancelled = False  # a close was refused while a lookup may be pending: do not launch
        # Broker reconnect (ADR-0009): what Connect launched, password included, kept until the
        # series ends; the attempts made in the current series; the wait before the next one
        self.reconnect: BrokerReconnect | None = None
        self.reconnect_attempts = 0
        self.reconnect_timer = QTimer(self)
        self.reconnect_timer.setSingleShot(True)
        self.reconnect_timer.setInterval(BROKER_RECONNECT_DELAY_MS)
        self.reconnect_timer.timeout.connect(self._reconnect)

        self.process = QProcess(self)
        # Separate channels: a merged stdout line could be cut by stderr lines (AttemptDigest)
        self.process.setProcessChannelMode(QProcess.ProcessChannelMode.SeparateChannels)
        self.process.readyReadStandardOutput.connect(self._read_output)
        self.process.readyReadStandardError.connect(self._read_output)
        self.process.finished.connect(self._process_finished)
        self.process.errorOccurred.connect(self._process_error)

        self._build_ui()
        self._restore_state(initial_file)
        self._update_password_placeholder()

        if not self.freerdp:
            self._log("WARNING: sdl-freerdp3 (FreeRDP 3) not found in PATH.\n"
                      "Install the pacman package freerdp:  sudo pacman -S freerdp")
            self.connect_btn.setEnabled(False)

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        layout = QVBoxLayout(self)

        file_box = QGroupBox(".rdp file")
        file_layout = QHBoxLayout(file_box)
        self.file_edit = QLineEdit()
        self.file_edit.setPlaceholderText("Select a .rdp file…")
        self.file_edit.setReadOnly(True)
        browse_btn = QPushButton("Browse…")
        browse_btn.clicked.connect(self._browse_file)
        file_layout.addWidget(self.file_edit, 1)
        file_layout.addWidget(browse_btn)
        layout.addWidget(file_box)

        cred_box = QGroupBox("Credentials")
        cred_layout = QFormLayout(cred_box)
        self.host_label = QLabel("—")
        self.host_label.setStyleSheet("font-weight: bold;")
        self.user_edit = QLineEdit()
        self.user_edit.setPlaceholderText("DOMAIN\\user  (or a bare user name)")
        self.pass_edit = QLineEdit()
        self.pass_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.domain_edit = QLineEdit()
        self.domain_edit.setPlaceholderText("e.g. CONTOSO")
        cred_layout.addRow("Server:", self.host_label)
        cred_layout.addRow("Username:", self.user_edit)
        cred_layout.addRow("Password:", self.pass_edit)
        cred_layout.addRow("Domain:", self.domain_edit)
        self.remember_chk = QCheckBox("Remember password")
        cred_layout.addRow("", self.remember_chk)
        self.user_edit.textChanged.connect(self._update_password_placeholder)
        self.domain_edit.textChanged.connect(self._update_password_placeholder)
        self.remember_chk.toggled.connect(self._update_password_placeholder)
        layout.addWidget(cred_box)

        opts_box = QGroupBox("Options")
        opts_layout = QVBoxLayout(opts_box)
        self.fullscreen_chk = QCheckBox("Full screen")
        self.clipboard_chk = QCheckBox("Share clipboard")
        self.drives_chk = QCheckBox("Share drives and mounted media")
        self.media_chk = QCheckBox("Share microphone and webcam")
        self.multimon_chk = QCheckBox("Use all monitors")
        self.dynamic_chk = QCheckBox("Dynamic resolution")
        self.look_chk = QCheckBox("Low bandwidth look")
        self.cert_chk = QCheckBox("Ignore the server certificate (not recommended)")
        for chk in (self.fullscreen_chk, self.multimon_chk, self.dynamic_chk, self.look_chk,
                    self.clipboard_chk, self.drives_chk, self.media_chk, self.cert_chk):
            opts_layout.addWidget(chk)

        scale_layout = QHBoxLayout()
        self.follow_display_chk = QCheckBox("Follow display scale")
        self.scale_spin = QSpinBox()
        self.scale_spin.setRange(100, 500)
        self.scale_spin.setSingleStep(5)
        self.scale_spin.setSuffix(" %")
        self.follow_display_chk.toggled.connect(self._sync_scale_enabled)
        scale_layout.addWidget(self.follow_display_chk)
        scale_layout.addWidget(QLabel("Fixed scale:"))
        scale_layout.addWidget(self.scale_spin)
        scale_layout.addStretch(1)
        opts_layout.addLayout(scale_layout)

        extra_layout = QHBoxLayout()
        self.extra_edit = QLineEdit()
        self.extra_edit.setPlaceholderText("e.g. /kbd:layout:0x410")
        extra_layout.addWidget(QLabel("Extra arguments:"))
        extra_layout.addWidget(self.extra_edit, 1)
        opts_layout.addLayout(extra_layout)
        layout.addWidget(opts_box)

        btn_layout = QHBoxLayout()
        # Enter triggers the default button: it is disabled while a session is running
        self.connect_btn = QPushButton("Connect")
        self.connect_btn.setDefault(True)
        self.connect_btn.clicked.connect(self._connect)
        self.disconnect_btn = QPushButton("Disconnect")
        self.disconnect_btn.setAutoDefault(False)
        self.disconnect_btn.setEnabled(False)
        self.disconnect_btn.clicked.connect(self._disconnect)
        quit_btn = QPushButton("Close")
        quit_btn.clicked.connect(self.close)
        btn_layout.addWidget(self.disconnect_btn)
        btn_layout.addStretch(1)
        btn_layout.addWidget(quit_btn)
        btn_layout.addWidget(self.connect_btn)
        layout.addLayout(btn_layout)

        # Failure message (hint): no close button, cleared on the next Connect
        self.failure_box = QFrame()
        self.failure_box.setFrameShape(QFrame.Shape.StyledPanel)
        failure_layout = QHBoxLayout(self.failure_box)
        failure_icon = QLabel()
        failure_icon.setPixmap(self.style().standardIcon(
            QStyle.StandardPixmap.SP_MessageBoxWarning).pixmap(32, 32))
        failure_icon.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.failure_label = QLabel()
        self.failure_label.setTextFormat(Qt.TextFormat.PlainText)
        self.failure_label.setWordWrap(True)
        self.failure_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        failure_layout.addWidget(failure_icon)
        failure_layout.addWidget(self.failure_label, 1)
        self.failure_box.hide()
        layout.addWidget(self.failure_box)

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumHeight(120)
        self.log_view.setPlaceholderText("FreeRDP output…")
        layout.addWidget(self.log_view)

    # ------------------------------------------------------------- State
    def _sync_scale_enabled(self):
        self.scale_spin.setEnabled(not self.follow_display_chk.isChecked())

    def _restore_state(self, initial_file: str | None):
        s = self.settings
        self.user_edit.setText(s.value("last_user", ""))
        self.domain_edit.setText(s.value("last_domain", ""))
        self.scale_spin.setValue(s.value("scale", 120, type=int))
        self.follow_display_chk.setChecked(s.value("follow_display", True, type=bool))
        self._sync_scale_enabled()  # setChecked emits nothing when the value is unchanged
        self.clipboard_chk.setChecked(s.value("clipboard", True, type=bool))
        self.cert_chk.setChecked(s.value("cert_ignore", False, type=bool))
        self.look_chk.setChecked(s.value("low_bandwidth_look", False, type=bool))
        self.remember_chk.setChecked(s.value("remember_password", False, type=bool))
        self.extra_edit.setText(s.value("extra_args", ""))
        last_file = initial_file or s.value("last_file", "")
        if last_file and Path(last_file).is_file():
            self._load_rdp_file(Path(last_file))

    def _update_password_placeholder(self, *_):
        """Placeholder from the Saved password flag of the current account; no wallet read."""
        key = account_key(self.user_edit.text(), self.domain_edit.text())
        saved = (self.remember_chk.isChecked()
                 and self.settings.value(saved_flag_setting(key), False, type=bool))
        self.pass_edit.setPlaceholderText(SAVED_PASSWORD_PLACEHOLDER if saved else "")

    def _set_saved_flag(self, key: tuple[str, str], saved: bool):
        """The flag is a hint only, never proof that the wallet holds the entry."""
        if saved:
            self.settings.setValue(saved_flag_setting(key), True)
        else:
            self.settings.remove(saved_flag_setting(key))
        self._update_password_placeholder()

    def _browse_file(self):
        start_dir = str(Path(self.file_edit.text()).parent) if self.file_edit.text() else ""
        path, _ = QFileDialog.getOpenFileName(
            self, "Select RDP file", start_dir, "RDP files (*.rdp);;All files (*)")
        if path:
            self._load_rdp_file(Path(path))

    def _load_rdp_file(self, path: Path):
        self.file_edit.setText(str(path))
        p = self.params = parse_rdp_file(path)
        host = p.get("full address", "—")
        self.host_label.setText(host)

        if p.get("username") and not self.user_edit.text():
            self.user_edit.setText(p["username"])
        if p.get("domain") and not self.domain_edit.text():
            self.domain_edit.setText(p["domain"])
        # Suggest the domain from an FQDN (HOST.CONTOSO.COM -> CONTOSO)
        name = host.partition(":")[0]
        if (not self.domain_edit.text() and name.count(".") >= 2
                and not name.replace(".", "").isdigit()):
            self.domain_edit.setText(name.split(".")[1].upper())

        # Initial state from the file; for drives and microphone the last saved choice wins
        s = self.settings
        self.fullscreen_chk.setChecked(p.get("screen mode id") == "2")
        self.multimon_chk.setChecked(p.get("use multimon") == "1")
        self.dynamic_chk.setChecked(p.get("dynamic resolution") == "1")
        self.drives_chk.setChecked(s.value(
            "share_drives",
            p.get("redirectdrives") == "1" or bool(p.get("drivestoredirect")), type=bool))
        self.media_chk.setChecked(s.value(
            "share_media",
            p.get("audiocapturemode") == "1" or bool(p.get("camerastoredirect")), type=bool))

        self._log(f"Loaded: {path.name}  →  {host}")
        (self.pass_edit if self.user_edit.text() else self.user_edit).setFocus()

    # --------------------------------------------------------- Connection
    def _running(self) -> bool:
        return self.process.state() != QProcess.ProcessState.NotRunning

    def _set_running(self, running: bool):
        self.connect_btn.setEnabled(not running)
        self.disconnect_btn.setEnabled(running)
        self.disconnect_btn.setText("Disconnect")

    def _disconnect(self):
        # Ends the series too: the session the user leaves must not come back
        self._end_reconnect("Automatic reconnection stopped.")
        if self._running():
            self.process.terminate()

    def _end_reconnect(self, note: str = ""):
        """End the broker reconnect series, if any, and drop the password it kept; note is
        logged only when the series was waiting for its next attempt."""
        if note and self.reconnect_timer.isActive():
            self._log(note)
            self.failure_box.hide()
        self.reconnect_timer.stop()
        self.reconnect = None
        self.reconnect_attempts = 0
        if not self._running():
            self._set_running(False)

    def _schedule_reconnect(self):
        self.reconnect_attempts += 1
        text = (f"Connection lost. Reconnecting through the broker ({self.reconnect_attempts} of "
                f"{BROKER_RECONNECT_ATTEMPTS}) in {BROKER_RECONNECT_DELAY_MS // 1000} s…")
        self._log(text)
        self.disconnect_btn.setEnabled(True)
        self.disconnect_btn.setText("Stop")
        self.reconnect_timer.start()
        self._show_failure(text)

    def _show_failure(self, text: str):
        """Inline message, with the launcher window brought back in front of the session."""
        self.failure_label.setText(text)
        self.failure_box.show()
        self.showNormal()
        self.raise_()

    def _reconnect(self):
        # Every path that drops self.reconnect also stops the timer, and the timer starts only
        # after the attempt finished
        r = self.reconnect
        self._launch(r.rdp_file, r.user, r.domain, r.key, r.password, typed=False)

    def _session_overrides(self) -> dict[str, str]:
        return session_overrides(fullscreen=self.fullscreen_chk.isChecked(),
                                 clipboard=self.clipboard_chk.isChecked(),
                                 drives=self.drives_chk.isChecked(), media=self.media_chk.isChecked(),
                                 multimon=self.multimon_chk.isChecked(), dynamic=self.dynamic_chk.isChecked())

    def _build_args(self, rdp: Path, user: str, domain: str, password: str) -> list[str]:
        args = [str(rdp), f"/u:{user}"]
        # FreeRDP parses DOMAIN\user and user@domain on its own
        if domain and "\\" not in user and "@" not in user:
            args.append(f"/d:{domain}")
        args += [
            f"/p:{password}",
            "/cert:ignore" if self.cert_chk.isChecked() else "/cert:tofu",
            # With multitransport the RDS broker sends RDSTLS credentials that the
            # target server rejects: the Windows login screen appears
            "-multitransport",
            # The connection dialog stays open ~15 s after an error, which delays every broker
            # reconnect; the launcher's inline message explains failures instead (ADR-0009)
            "-sdl-connection-dialog",
            # Forces NTLM: Negotiate skips both Kerberos entries before libkrb5 is touched (ADR-0012)
            "/auth-pkg-list:!kerberos,!u2u",
            # The session window gets the launcher's app_id, so the desktop groups it with the launcher
            f"/wm-class:{APP_NAME}",
        ]
        if not self.follow_display_chk.isChecked():
            args.append(f"/scale-desktop:{self.scale_spin.value()}")
        if self.look_chk.isChecked():
            args += ["-menu-anims", "-aero", "-themes", "-window-drag"]
        return args + shlex.split(self.extra_edit.text())

    def _connect(self):
        if self._running():
            return
        self.launch_cancelled = False
        self._end_reconnect("Automatic reconnection replaced by Connect.")
        rdp_file = Path(self.file_edit.text())
        if not rdp_file.is_file():
            QMessageBox.warning(self, "Missing file", "Select a valid .rdp file first.")
            return
        user = self.user_edit.text().strip()
        if not user:
            QMessageBox.warning(self, "Missing value", "Enter the username.")
            self.user_edit.setFocus()
            return
        domain = self.domain_edit.text().strip()
        key = account_key(user, domain)
        remember = self.remember_chk.isChecked()
        password = self.pass_edit.text()
        if not remember:
            # Unticking is the only way to forget (ADR-0004): fire and forget
            self.passwords.clear(key, lambda: self._set_saved_flag(key, False))
        elif not password.strip():
            # The wallet is read only here (ADR-0004): no unlock prompt before Connect
            # Inputs stay locked until the lookup ends: the account must not change meanwhile
            self._set_lookup_pending(True)
            self.passwords.lookup(
                key, lambda saved: self._lookup_done(rdp_file, user, domain, key, saved))
            return
        if not password.strip():
            self._ask_password()
            return
        self._launch(rdp_file, user, domain, key if remember else None, password, typed=True)

    def _ask_password(self):
        QMessageBox.warning(self, "Missing value", "Enter the password.")
        self.pass_edit.setFocus()

    def _set_lookup_pending(self, pending: bool):
        for widget in (self.user_edit, self.pass_edit, self.domain_edit,
                       self.remember_chk, self.connect_btn):
            widget.setEnabled(not pending)

    def _lookup_done(self, rdp_file: Path, user: str, domain: str, key: tuple[str, str],
                     saved: str | None):
        self._set_lookup_pending(False)
        if self._closed:
            return
        if self.launch_cancelled:
            self._log("Connect cancelled: a close was requested while the wallet was busy.")
            return
        if saved is None:
            self._set_saved_flag(key, False)
            self._log("No saved password for this account.")
            self._ask_password()
            return
        self._set_saved_flag(key, True)  # also flags a password stored before the flag existed (#27)
        self._log("Using the saved password.")
        self._launch(rdp_file, user, domain, key, saved, typed=False)

    def _launch(self, rdp_file: Path, user: str, domain: str, key: tuple[str, str] | None,
                password: str, typed: bool):
        """Start the session as user/domain (captured at Connect); key is the account whose
        Saved password follows the outcome, if any."""
        try:
            self.session_rdp = write_session_rdp(rdp_file, self._session_overrides())
            args = self._build_args(self.session_rdp, user, domain, password)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Error", f"Unable to prepare the connection:\n{exc}")
            syslog.syslog(*journal_entry(None, False, [], []))  # a failed start (ADR-0011)
            self._end_reconnect()
            self._cleanup()
            return

        s = self.settings
        s.setValue("last_file", str(rdp_file))
        s.setValue("last_user", user)
        s.setValue("last_domain", domain)
        s.setValue("scale", self.scale_spin.value())
        s.setValue("follow_display", self.follow_display_chk.isChecked())
        s.setValue("clipboard", self.clipboard_chk.isChecked())
        s.setValue("cert_ignore", self.cert_chk.isChecked())
        s.setValue("low_bandwidth_look", self.look_chk.isChecked())
        s.setValue("share_drives", self.drives_chk.isChecked())
        s.setValue("share_media", self.media_chk.isChecked())
        s.setValue("extra_args", self.extra_edit.text())
        s.setValue("remember_password", self.remember_chk.isChecked())
        self.session_key = key
        self.reconnect = BrokerReconnect(rdp_file, user, domain, key, password)
        # A password that came from the wallet is not written back
        self.session_password = password if typed and key else None

        # The Logon confirmation is watched for every account: it also starts a broker reconnect
        self.digest.reset(account_key(user, domain))
        self.failure_box.hide()
        self._log(f"Starting {Path(self.freerdp).name} → {self.host_label.text()} …")
        self._log("  args: " + " ".join(
            "/p:********" if a.startswith("/p:") else a for a in args[1:]))
        self._set_running(True)

        # Arguments via environment variable: they do not show up in `ps`
        env = QProcessEnvironment.systemEnvironment()
        env.insert("FREERDP_ARGS", "\n".join(args))
        # Backstop only: /auth-pkg-list forces NTLM (ADR-0012); this keeps Kerberos from a
        # krb5 configuration or ccache if the list is ever not in effect
        env.insert("KRB5_CONFIG", "/dev/null")
        env.remove("KRB5CCNAME")
        self.process.setProcessEnvironment(env)
        # A FreeRDP that cannot run is started directly: through stdbuf it would end as exit 127
        # instead of failing to start
        stdbuf = shutil.which("stdbuf") if os.access(self.freerdp, os.X_OK) else None
        self.process.start(*freerdp_command(self.freerdp, stdbuf))
        # stdin closed: any FreeRDP prompt fails immediately instead of hanging
        self.process.closeWriteChannel()
        self.pass_edit.clear()

    def _read_output(self):
        for channel, read in (("stdout", self.process.readAllStandardOutput),
                              ("stderr", self.process.readAllStandardError)):
            raw = bytes(read()).decode(errors="replace")
            new_markers = self.digest.feed(raw, channel)
            text = raw.strip()
            if text:
                self._log(text)
            self._log_notes(new_markers)
        self._store_if_confirmed()

    def _store_if_confirmed(self):
        """Store the typed password once, when the Logon confirmation is seen (ADR-0008)."""
        if self.digest.logon_confirmed and self.session_key and self.session_password:
            key = self.session_key

            def stored():
                self._log(f"Password saved for {account_name(key)}.")
                self._set_saved_flag(key, True)
            self.passwords.store(key, self.session_password, stored)
            self.session_password = None

    def _log_notes(self, markers: list[str]):
        for marker in markers:
            self._log(f"NOTE: {LOG_HINTS[marker]}")

    def _process_finished(self, exit_code: int, status):
        self._read_output()  # output still buffered on either channel belongs to this attempt
        self._log_notes(self.digest.finish())
        self._store_if_confirmed()
        crashed = status != QProcess.ExitStatus.NormalExit
        if not crashed:
            self._log(f"Session ended (code {exit_code}).")
            if exit_code == 147 and self.digest.logon_confirmed:
                self._log(f"NOTE: {DROPPED_AFTER_LOGON}")
            elif hint := EXIT_HINTS.get(exit_code):
                self._log(f"NOTE: {hint}")
        else:
            self._log(f"FreeRDP terminated by signal {exit_code}.")
        # Only deletion follows the exit code (ADR-0007, ADR-0008): a signal decides nothing
        if not crashed and password_unusable(exit_code):
            if key := self.session_key:
                self.passwords.clear(key, lambda: self._set_saved_flag(key, False))
            self.pass_edit.clear()
        user = self.reconnect.user if self.reconnect else ""
        hints = [*self.digest.hint_lines]
        if upn_hint_fires(exit_code, crashed, self.digest.text(), user):
            hints.append(UPN_AFTER_REDIRECT)
        syslog.syslog(*journal_entry(exit_code, crashed, [*self.digest.error_names], hints))
        if self.digest.logon_confirmed:
            self.reconnect_attempts = 0  # the session was up: a later drop starts a new series
        lost = bool(self.reconnect) and network_lost(exit_code, crashed, self.digest,
                                                     self.reconnect_attempts)
        if lost and self.reconnect_attempts < BROKER_RECONNECT_ATTEMPTS:
            self._cleanup()
            self._schedule_reconnect()
            return
        message = failure_message(exit_code, crashed, self.digest.text(), lost,
                                  logged_on=self.digest.logon_confirmed, user=user)
        self._end_reconnect()
        if message:
            self._show_failure(message)
            self.activateWindow()
        self._cleanup()

    def _process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self._log(f"Unable to start {self.freerdp}: {self.process.errorString()}")
            syslog.syslog(*journal_entry(None, False, [], []))
            self._end_reconnect()
            self._cleanup()

    def _cleanup(self):
        if self.session_rdp:
            self.session_rdp.unlink(missing_ok=True)
            self.session_rdp = None
        self.session_key = None
        self.session_password = None
        # The environment holds FREERDP_ARGS, so the password: do not keep a reference to it after the session
        self.process.setProcessEnvironment(QProcessEnvironment())
        self._set_running(False)

    def closeEvent(self, event):
        # Closing the window would end the session or drop a pending store/clear: minimize instead
        if self._running():
            event.ignore()
            self.showMinimized()
        elif self.passwords.writing():
            self._log("Waiting for the wallet to finish before closing…")
            self.launch_cancelled = True  # a lookup queued behind the write must not launch a session
            self._end_reconnect()  # nor a broker reconnect waiting for its turn
            event.ignore()
            self.showMinimized()
        else:
            self._end_reconnect()
            self._closed = True

    def reject(self):
        # Esc is a close: closeEvent holds the close rules (nothing reads the dialog result)
        self.close()

    def _log(self, message: str):
        self.log_view.appendPlainText(message)


def open_journal():
    # APP_NAME is also the journal tag: `journalctl -t rdp-launcher`
    syslog.openlog(APP_NAME)


def main():
    open_journal()
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setDesktopFileName(APP_NAME)

    window = RdpLauncher(sys.argv[1] if len(sys.argv) > 1 else None)
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
