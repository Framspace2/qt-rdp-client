#!/usr/bin/env python3
"""Phase 0b - RDP diagnostics: negotiation probe (no credentials) + one test connection.

Usage:  python3 rdp-diag.py File.rdp user DOMAIN [extra FreeRDP flags...]
E.g.:   python3 rdp-diag.py Development.rdp first.last GRAPHIMECCGROUP -multitransport
Writes rdp-diag-report.txt to the current directory (the password is not saved).
"""
import getpass
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
from pathlib import Path

FLAGS = ["/cert:ignore", "/clipboard", "/floatbar:sticky:off,default:visible",
         "/scale-desktop:120"]
LOG = ("/log-filters:com.freerdp.core.nego:DEBUG,"
       "com.freerdp.core.redirection:DEBUG,com.freerdp.core.connection:DEBUG")
MAX_LINES = 400  # negotiation is at the start of the log

# MS-RDPBCGR 2.2.1.1.1 / 2.2.1.2.1 / 2.2.1.2.2
PROTOCOLS = {0: "RDP", 1: "SSL", 2: "HYBRID", 4: "RDSTLS", 8: "HYBRID_EX"}
FAILURES = {1: "SSL_REQUIRED_BY_SERVER", 2: "SSL_NOT_ALLOWED_BY_SERVER",
            3: "SSL_CERT_NOT_ON_SERVER", 4: "INCONSISTENT_FLAGS",
            5: "HYBRID_REQUIRED_BY_SERVER", 6: "SSL_WITH_USER_AUTH_REQUIRED_BY_SERVER"}
REQUESTS = {0x0B: "SSL|HYBRID|HYBRID_EX  (FreeRDP to the broker)",
            0x03: "SSL|HYBRID            (NLA)",
            0x05: "SSL|RDSTLS            (FreeRDP after redirect)",
            0x0F: "SSL|HYBRID|RDSTLS|HYBRID_EX",
            0x01: "SSL                   (TLS only)",
            0x00: "RDP                   (standard security)"}


def probe(host: str, port: int, requested: int) -> str:
    """Send only the X.224 Connection Request and read the response: no login."""
    cookie = b"Cookie: mstshash=probe\r\n"
    neg = struct.pack("<BBHI", 1, 0, 8, requested)
    x224 = bytes([6 + len(cookie) + len(neg), 0xE0, 0, 0, 0, 0, 0]) + cookie + neg
    try:
        with socket.create_connection((host, port), 5) as s:
            s.sendall(struct.pack(">BBH", 3, 0, 4 + len(x224)) + x224)
            data = s.recv(64)
    except OSError as exc:
        return f"error: {exc}"
    if len(data) < 19:
        return "response without negotiation data"
    kind, _, _, code = struct.unpack("<BBHI", data[11:19])
    if kind == 2:
        return "accepts  -> " + PROTOCOLS.get(code, hex(code))
    return "rejects  -> " + FAILURES.get(code, hex(code))


def main():
    if len(sys.argv) < 4:
        sys.exit(__doc__)
    src, user, domain, extra = Path(sys.argv[1]), sys.argv[2], sys.argv[3].upper(), sys.argv[4:]
    freerdp = shutil.which("xfreerdp3") or sys.exit("xfreerdp3 not found")

    raw = src.read_bytes()
    text = raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig")
    params = {l.split(":", 1)[0].strip().lower(): l.strip().split(":", 2)[-1]
              for l in text.splitlines() if l.strip()}
    host, _, port = params.get("full address", "").partition(":")
    port = int(port or params.get("server port", 3389))

    report = open("rdp-diag-report.txt", "w", encoding="utf-8")

    def log(*parts):
        print(*parts, file=report, flush=True)

    def log_probe(target: str):
        log(f"\n== Negotiation probe {target}:{port}")
        for requested, label in REQUESTS.items():
            log(f"  0x{requested:02X} {label}: {probe(target, port, requested)}")

    version = subprocess.run([freerdp, "--version"], capture_output=True, text=True).stdout
    log("== Environment\n" + version.strip())
    log_probe(host)

    password = getpass.getpass(f"Password for {user}: ")
    print("One test connection: watch what appears, then close the session\n"
          "(X on the floating bar). Do not type the password into the Windows screen.")
    args = [str(src), f"/u:{user}", f"/d:{domain}", f"/p:{password}"]
    args += (["/f"] if params.get("screen mode id") == "2" else []) + FLAGS + [LOG] + extra
    env = os.environ | {"KRB5_CONFIG": "/dev/null", "FREERDP_ARGS": "\n".join(args)}
    env.pop("KRB5CCNAME", None)
    input("Press Enter to start... ")
    proc = subprocess.run(
        [freerdp, "/args-from:env:FREERDP_ARGS"], env=env, stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
    seen = input("What did you see? [d]esktop / [l]ogin Windows (Other user) / [e]rror: ")

    lines = proc.stdout.splitlines()
    log(f"\n== Test with extra flags: {' '.join(extra) or '(none)'}")
    log(f"observed outcome: {seen} | exit code: {proc.returncode}")
    log("\n".join(lines[:MAX_LINES]) + f"\n(total lines: {len(lines)})")

    for target in dict.fromkeys(re.findall(r"TargetNetAddresses\[\d+\]: (\S+)", proc.stdout)):
        log_probe(target)

    print(f"\nReport: {Path(report.name).resolve()}")


if __name__ == "__main__":
    main()
