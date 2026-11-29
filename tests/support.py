"""rdp-launcher.py loaded as a module for the tests: headless, and with QSettings and session .rdp
files kept away from the real config and runtime dirs even outside check.sh."""

import importlib.util
import os
import sys
import tempfile
from unittest import mock
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_config = tempfile.TemporaryDirectory()
os.environ["XDG_CONFIG_HOME"] = _config.name
_runtime = tempfile.TemporaryDirectory()
os.chmod(_runtime.name, 0o700)
os.environ["XDG_RUNTIME_DIR"] = _runtime.name

# check.sh runs the suite once per installed binding and names it in QT_BINDING. The launcher
# prefers PySide6, so PyQt6 is only reached when PySide6 is hidden from the import system.
_binding = os.environ.get("QT_BINDING")
if _binding == "PyQt6":
    sys.modules["PySide6"] = None

_spec = importlib.util.spec_from_file_location(
    "rdp_launcher", Path(__file__).resolve().parent.parent / "rdp-launcher.py")
launcher = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(launcher)
if _binding and not launcher.QProcess.__module__.startswith(_binding):
    raise RuntimeError(f"QT_BINDING={_binding}, but the launcher loaded {launcher.QProcess.__module__}")

# No test may reach the real system journal (ADR-0011): tests inspect and reset these mocks
launcher.syslog.syslog = mock.Mock()
launcher.syslog.openlog = mock.Mock()
