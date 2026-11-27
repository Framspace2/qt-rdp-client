#!/usr/bin/env python3
"""
RDP Quick Launcher — GUI Qt per lanciare connessioni RDP con FreeRDP 3.

Seleziona un file .rdp, chiede utente e password e avvia xfreerdp.

Dipendenze (Arch / CachyOS):
    sudo pacman -S pyside6 freerdp
(oppure python-pyqt6 al posto di pyside6)

Uso:
    python3 rdp-launcher.py [file.rdp]
"""

import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

try:
    from PySide6.QtCore import QProcess, QProcessEnvironment, QSettings
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import (
        QApplication, QCheckBox, QDialog, QFileDialog, QFormLayout, QGroupBox,
        QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
        QPushButton, QSpinBox, QVBoxLayout,
    )
except ImportError:
    try:
        from PyQt6.QtCore import QProcess, QProcessEnvironment, QSettings
        from PyQt6.QtGui import QIcon
        from PyQt6.QtWidgets import (
            QApplication, QCheckBox, QDialog, QFileDialog, QFormLayout, QGroupBox,
            QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
            QPushButton, QSpinBox, QVBoxLayout,
        )
    except ImportError:
        sys.exit("Errore: serve PySide6 o PyQt6.\nInstalla con:  sudo pacman -S pyside6")


APP_NAME = "rdp-launcher"

# Codici di uscita di xfreerdp (client/X11/xfreerdp.h) che meritano una spiegazione
_ARGS = "Argomenti non validi oppure problema di licenze sul server: vedi il log."
_NET = "Server non raggiungibile: controlla rete, VPN e nome host."
_CRED = ("Credenziali rifiutate: controlla utente, dominio e password. "
         "Non insistere, l'account può bloccarsi.")
_DENIED = "Account disabilitato, scaduto o non autorizzato: contatta l'IT."
_EXPIRED = "Password scaduta o da cambiare: cambiala da un PC Windows o chiedi all'IT."
EXIT_HINTS = {
    **dict.fromkeys((*range(16, 27), 128), _ARGS),
    **dict.fromkeys((131, 139, 140, 141), _NET),
    **dict.fromkeys((132, 134, 154, 159), _CRED),
    **dict.fromkeys((148, 149, 152), _EXPIRED),
    **dict.fromkeys((151, 155, 156, 157, 158), _DENIED),
    133: "Il server ha rifiutato i protocolli di sicurezza proposti.",
    135: "Account bloccato: contatta l'IT.",
    143: "Handshake TLS fallito o certificato del server cambiato. Se il cambio è "
         "previsto, elimina il suo file in ~/.config/freerdp/server/ e riconnetti.",
    147: "Connessione interrotta durante l'avvio: rete instabile o TLS incompatibile.",
}

# Frammenti dell'output di xfreerdp -> nota per l'utente
LOG_HINTS = {
    "LB_PASSWORD_IS_PK_ENCRYPTED":
        "il broker ha inviato credenziali RDSTLS, l'accesso automatico fallirà "
        "(controlla che -multitransport non sia stato rimosso).",
    "SSL_NOT_ALLOWED_BY_SERVER":
        "il server di destinazione accetta solo la sicurezza RDP standard "
        "(canale debole): si corregge solo lato server.",
    "No certificate stored, automatically accepting":
        "primo collegamento a questo server: certificato memorizzato. Gli avvisi "
        "«HOST IDENTIFICATION» qui sopra sono attesi solo questa volta.",
    "Unexpected keyword":
        "FreeRDP non riconosce un argomento: controlla «Argomenti extra».",
}


def find_freerdp() -> str | None:
    """Trova xfreerdp 3: serve /args-from per non esporre la password in `ps`."""
    for binary in ("xfreerdp3", "xfreerdp"):
        path = shutil.which(binary)
        if not path:
            continue
        out = subprocess.run([path, "--version"], capture_output=True, text=True).stdout
        match = re.search(r"version (\d+)", out)
        if match and int(match[1]) >= 3:
            return path
    return None


def read_rdp_lines(path: Path) -> list[str]:
    """Righe non vuote di un .rdp: UTF-16 se c'è il BOM (mstsc), altrimenti UTF-8."""
    raw = path.read_bytes()
    encoding = "utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
    text = raw.decode(encoding, errors="replace")
    return [line.strip() for line in text.splitlines() if line.strip()]


def rdp_key(line: str) -> str:
    return line.split(":", 1)[0].strip().lower()


def parse_rdp_file(path: Path) -> dict[str, str]:
    """Chiavi del .rdp come dizionario (formato riga: chiave:tipo:valore)."""
    return {rdp_key(line): line.split(":", 2)[2].strip()
            for line in read_rdp_lines(path) if line.count(":") >= 2}


def write_session_rdp(source: Path, overrides: dict[str, str]) -> Path:
    """Copia privata del .rdp con le chiavi decise dalla GUI (0600, in XDG_RUNTIME_DIR)."""
    lines = [line for line in read_rdp_lines(source) if rdp_key(line) not in overrides]
    lines += [f"{key}:{value}" for key, value in overrides.items()]
    fd, name = tempfile.mkstemp(prefix="rdp-launcher-", suffix=".rdp",
                                dir=os.environ.get("XDG_RUNTIME_DIR"))
    with os.fdopen(fd, "w", encoding="utf-8") as tmp:
        tmp.write("\n".join(lines) + "\n")
    return Path(name)


class RdpLauncher(QDialog):
    def __init__(self, initial_file: str | None = None):
        super().__init__()
        self.setWindowTitle("RDP Quick Launcher")
        self.setWindowIcon(QIcon.fromTheme("krdc"))
        self.setMinimumWidth(480)

        self.settings = QSettings(APP_NAME, APP_NAME)
        self.params: dict[str, str] = {}
        self.session_rdp: Path | None = None
        self.shown_hints: set[str] = set()
        self.freerdp = find_freerdp()

        self.process = QProcess(self)
        self.process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.process.readyReadStandardOutput.connect(self._read_output)
        self.process.finished.connect(self._process_finished)
        self.process.errorOccurred.connect(self._process_error)

        self._build_ui()
        self._restore_state(initial_file)

        if not self.freerdp:
            self._log("ATTENZIONE: FreeRDP 3 (xfreerdp3) non trovato nel PATH.\n"
                      "Installa con:  sudo pacman -S freerdp")
            self.connect_btn.setEnabled(False)

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        layout = QVBoxLayout(self)

        file_box = QGroupBox("File .rdp")
        file_layout = QHBoxLayout(file_box)
        self.file_edit = QLineEdit()
        self.file_edit.setPlaceholderText("Seleziona un file .rdp…")
        self.file_edit.setReadOnly(True)
        browse_btn = QPushButton("Sfoglia…")
        browse_btn.clicked.connect(self._browse_file)
        file_layout.addWidget(self.file_edit, 1)
        file_layout.addWidget(browse_btn)
        layout.addWidget(file_box)

        cred_box = QGroupBox("Credenziali")
        cred_layout = QFormLayout(cred_box)
        self.host_label = QLabel("—")
        self.host_label.setStyleSheet("font-weight: bold;")
        self.user_edit = QLineEdit()
        self.user_edit.setPlaceholderText("nome.utente  (oppure utente@dominio.it)")
        self.pass_edit = QLineEdit()
        self.pass_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.domain_edit = QLineEdit()
        self.domain_edit.setPlaceholderText("es. GRAPHIMECCGROUP")
        cred_layout.addRow("Server:", self.host_label)
        cred_layout.addRow("Utente:", self.user_edit)
        cred_layout.addRow("Password:", self.pass_edit)
        cred_layout.addRow("Dominio:", self.domain_edit)
        layout.addWidget(cred_box)

        opts_box = QGroupBox("Opzioni")
        opts_layout = QVBoxLayout(opts_box)
        self.fullscreen_chk = QCheckBox("Schermo intero")
        self.clipboard_chk = QCheckBox("Condividi appunti")
        self.drives_chk = QCheckBox("Condividi dischi e supporti montati")
        self.media_chk = QCheckBox("Condividi microfono e webcam")
        self.floatbar_chk = QCheckBox("Barra flottante visibile, non fissa")
        self.cert_chk = QCheckBox("Ignora il certificato del server (sconsigliato)")
        for chk in (self.fullscreen_chk, self.clipboard_chk, self.drives_chk,
                    self.media_chk, self.floatbar_chk, self.cert_chk):
            opts_layout.addWidget(chk)

        scale_layout = QHBoxLayout()
        self.scale_spin = QSpinBox()
        self.scale_spin.setRange(100, 500)
        self.scale_spin.setSingleStep(5)
        self.scale_spin.setSuffix(" %")
        scale_layout.addWidget(QLabel("Scala desktop:"))
        scale_layout.addWidget(self.scale_spin)
        scale_layout.addStretch(1)
        opts_layout.addLayout(scale_layout)

        extra_layout = QHBoxLayout()
        self.extra_edit = QLineEdit()
        self.extra_edit.setPlaceholderText("es. /gfx /kbd:layout:0x410")
        extra_layout.addWidget(QLabel("Argomenti extra:"))
        extra_layout.addWidget(self.extra_edit, 1)
        opts_layout.addLayout(extra_layout)
        layout.addWidget(opts_box)

        btn_layout = QHBoxLayout()
        # Invio attiva il pulsante predefinito: a sessione attiva è disabilitato
        self.connect_btn = QPushButton("Connetti")
        self.connect_btn.setDefault(True)
        self.connect_btn.clicked.connect(self._connect)
        self.disconnect_btn = QPushButton("Disconnetti")
        self.disconnect_btn.setAutoDefault(False)
        self.disconnect_btn.setEnabled(False)
        self.disconnect_btn.clicked.connect(lambda: self.process.terminate())
        quit_btn = QPushButton("Chiudi")
        quit_btn.clicked.connect(self.close)
        btn_layout.addWidget(self.disconnect_btn)
        btn_layout.addStretch(1)
        btn_layout.addWidget(quit_btn)
        btn_layout.addWidget(self.connect_btn)
        layout.addLayout(btn_layout)

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumHeight(120)
        self.log_view.setPlaceholderText("Output di xfreerdp…")
        layout.addWidget(self.log_view)

    # ------------------------------------------------------------- Stato
    def _restore_state(self, initial_file: str | None):
        s = self.settings
        self.user_edit.setText(s.value("last_user", ""))
        self.domain_edit.setText(s.value("last_domain", ""))
        self.scale_spin.setValue(s.value("scale", 120, type=int))
        self.floatbar_chk.setChecked(s.value("floatbar", True, type=bool))
        self.clipboard_chk.setChecked(s.value("clipboard", True, type=bool))
        self.cert_chk.setChecked(s.value("cert_ignore", False, type=bool))
        self.extra_edit.setText(s.value("extra_args", ""))
        last_file = initial_file or s.value("last_file", "")
        if last_file and Path(last_file).is_file():
            self._load_rdp_file(Path(last_file))

    def _browse_file(self):
        start_dir = str(Path(self.file_edit.text()).parent) if self.file_edit.text() else ""
        path, _ = QFileDialog.getOpenFileName(
            self, "Seleziona file RDP", start_dir, "File RDP (*.rdp);;Tutti i file (*)")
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
        # Da un FQDN propone il dominio (GM-CB01.GRAPHIMECCGROUP.IT -> GRAPHIMECCGROUP)
        name = host.partition(":")[0]
        if (not self.domain_edit.text() and name.count(".") >= 2
                and not name.replace(".", "").isdigit()):
            self.domain_edit.setText(name.split(".")[1].upper())

        # Stato iniziale dal file; per dischi e microfono vale l'ultima scelta salvata
        s = self.settings
        self.fullscreen_chk.setChecked(p.get("screen mode id") == "2")
        self.drives_chk.setChecked(s.value(
            "share_drives",
            p.get("redirectdrives") == "1" or bool(p.get("drivestoredirect")), type=bool))
        self.media_chk.setChecked(s.value(
            "share_media",
            p.get("audiocapturemode") == "1" or bool(p.get("camerastoredirect")), type=bool))

        self._log(f"Caricato: {path.name}  →  {host}")
        (self.pass_edit if self.user_edit.text() else self.user_edit).setFocus()

    # --------------------------------------------------------- Connessione
    def _running(self) -> bool:
        return self.process.state() != QProcess.ProcessState.NotRunning

    def _set_running(self, running: bool):
        self.connect_btn.setEnabled(not running)
        self.disconnect_btn.setEnabled(running)

    def _session_overrides(self) -> dict[str, str]:
        """Chiavi del .rdp che la GUI impone, qualunque cosa dica il file."""
        overrides = {
            # Con il valore 0 FreeRDP salta del tutto la verifica del certificato
            "authentication level": "i:2",
            "screen mode id": f"i:{2 if self.fullscreen_chk.isChecked() else 1}",
            "redirectclipboard": f"i:{int(self.clipboard_chk.isChecked())}",
        }
        if not self.drives_chk.isChecked():
            overrides |= {"redirectdrives": "i:0", "drivestoredirect": "s:"}
        if not self.media_chk.isChecked():
            overrides |= {"audiocapturemode": "i:0", "camerastoredirect": "s:"}
        return overrides

    def _build_args(self, rdp: Path) -> list[str]:
        user = self.user_edit.text().strip()
        domain = self.domain_edit.text().strip()
        args = [str(rdp), f"/u:{user}"]
        # DOMINIO\utente e utente@dominio li interpreta FreeRDP da solo
        if domain and "\\" not in user and "@" not in user:
            args.append(f"/d:{domain}")
        args += [
            f"/p:{self.pass_edit.text()}",
            "/cert:ignore" if self.cert_chk.isChecked() else "/cert:tofu",
            # Con il multitransport il broker RDS invia credenziali RDSTLS che il
            # server di destinazione rifiuta: compare il login di Windows
            "-multitransport",
        ]
        if self.floatbar_chk.isChecked():
            args.append("/floatbar:sticky:off,default:visible")
        if self.scale_spin.value() != 100:
            args.append(f"/scale-desktop:{self.scale_spin.value()}")
        return args + shlex.split(self.extra_edit.text())

    def _connect(self):
        if self._running():
            return
        rdp_file = Path(self.file_edit.text())
        if not self.file_edit.text() or not rdp_file.is_file():
            QMessageBox.warning(self, "File mancante", "Seleziona prima un file .rdp valido.")
            return
        for edit, what in ((self.user_edit, "il nome utente"), (self.pass_edit, "la password")):
            if not edit.text().strip():
                QMessageBox.warning(self, "Dato mancante", f"Inserisci {what}.")
                edit.setFocus()
                return

        try:
            self.session_rdp = write_session_rdp(rdp_file, self._session_overrides())
            args = self._build_args(self.session_rdp)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Errore", f"Impossibile preparare la connessione:\n{exc}")
            self._cleanup()
            return

        s = self.settings
        s.setValue("last_file", str(rdp_file))
        s.setValue("last_user", self.user_edit.text().strip())
        s.setValue("last_domain", self.domain_edit.text().strip())
        s.setValue("scale", self.scale_spin.value())
        s.setValue("floatbar", self.floatbar_chk.isChecked())
        s.setValue("clipboard", self.clipboard_chk.isChecked())
        s.setValue("cert_ignore", self.cert_chk.isChecked())
        s.setValue("share_drives", self.drives_chk.isChecked())
        s.setValue("share_media", self.media_chk.isChecked())
        s.setValue("extra_args", self.extra_edit.text())

        self.shown_hints.clear()
        self._log(f"Avvio {Path(self.freerdp).name} → {self.host_label.text()} …")
        self._log("  args: " + " ".join(
            "/p:********" if a.startswith("/p:") else a for a in args[1:]))
        self._set_running(True)

        # Argomenti via variabile d'ambiente: non compaiono in `ps`
        env = QProcessEnvironment.systemEnvironment()
        env.insert("FREERDP_ARGS", "\n".join(args))
        # Kerberos fallisce comunque (il realm sarebbe il nome NetBIOS): senza
        # configurazione krb5 il ripiego su NTLM è immediato
        env.insert("KRB5_CONFIG", "/dev/null")
        env.remove("KRB5CCNAME")
        self.process.setProcessEnvironment(env)
        self.process.start(self.freerdp, ["/args-from:env:FREERDP_ARGS"])
        # stdin chiuso: un eventuale prompt di FreeRDP fallisce subito invece di bloccarsi
        self.process.closeWriteChannel()
        self.pass_edit.clear()

    def _read_output(self):
        text = bytes(self.process.readAllStandardOutput()).decode(errors="replace").strip()
        if not text:
            return
        self._log(text)
        for marker, hint in LOG_HINTS.items():
            if marker in text and marker not in self.shown_hints:
                self.shown_hints.add(marker)
                self._log(f"NOTA: {hint}")

    def _process_finished(self, exit_code: int, status):
        if status == QProcess.ExitStatus.NormalExit:
            self._log(f"Sessione terminata (codice {exit_code}).")
            if hint := EXIT_HINTS.get(exit_code):
                self._log(f"NOTA: {hint}")
                self.showNormal()
        else:
            self._log(f"FreeRDP interrotto dal segnale {exit_code}.")
        self._cleanup()

    def _process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self._log(f"Impossibile avviare {self.freerdp}: {self.process.errorString()}")
            self._cleanup()

    def _cleanup(self):
        if self.session_rdp:
            self.session_rdp.unlink(missing_ok=True)
            self.session_rdp = None
        self._set_running(False)

    def closeEvent(self, event):
        # Chiudere la finestra terminerebbe la sessione: la riduce a icona
        if self._running():
            event.ignore()
            self.showMinimized()

    def _log(self, message: str):
        self.log_view.appendPlainText(message)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setDesktopFileName(APP_NAME)

    window = RdpLauncher(sys.argv[1] if len(sys.argv) > 1 else None)
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
