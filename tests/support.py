"""rdp-launcher.py loaded as a module for the tests: headless, and with QSettings and session .rdp
files kept away from the real config and runtime dirs even outside check.sh."""

import importlib.util
import os
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_config = tempfile.TemporaryDirectory()
os.environ["XDG_CONFIG_HOME"] = _config.name
_runtime = tempfile.TemporaryDirectory()
os.chmod(_runtime.name, 0o700)
os.environ["XDG_RUNTIME_DIR"] = _runtime.name

_spec = importlib.util.spec_from_file_location(
    "rdp_launcher", Path(__file__).resolve().parent.parent / "rdp-launcher.py")
launcher = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(launcher)
