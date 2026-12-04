#!/usr/bin/env bash
#
# Repository checks: syntax of every Python and shell script, then the unittest suite in tests/,
# once per installed Qt binding (PySide6, PyQt6), because the launcher must run unchanged on both.
# Run before finishing a change; the pre-commit hook runs it too.
#
# Usage: scripts/check.sh   (from anywhere inside the repository)
# REQUIRE_BINDINGS=1 (set by CI) turns a missing binding into a failure instead of a skip.

set -euo pipefail
cd "$(git rev-parse --show-toplevel)"

mapfile -t py_files < <(git ls-files --cached --others --exclude-standard '*.py')
mapfile -t sh_files < <(git ls-files --cached --others --exclude-standard '*.sh' 'scripts/git-hooks/*')

status=0

# compile() instead of py_compile: same syntax check, no __pycache__ left behind
if [[ ${#py_files[@]} -gt 0 ]]; then
    python3 -c '
import sys
failed = False
for name in sys.argv[1:]:
    try:
        with open(name, encoding="utf-8") as f:
            compile(f.read(), name, "exec")
    except SyntaxError as exc:
        print(f"✗ {exc.filename}:{exc.lineno}: {exc.msg}", file=sys.stderr)
        failed = True
sys.exit(failed)
' "${py_files[@]}" || status=1
fi

for f in "${sh_files[@]}"; do
    bash -n "$f" || { echo "✗ $f: shell syntax error" >&2; status=1; }
done

# Headless and isolated: XDG_CONFIG_HOME and XDG_RUNTIME_DIR point at a temp dir removed on exit,
# so no test can touch the real QSettings or the real runtime dir
if [[ -d tests ]]; then
    xdg_tmp="$(mktemp -d)"
    trap 'rm -rf "$xdg_tmp"' EXIT
    export XDG_CONFIG_HOME="$xdg_tmp/config" XDG_RUNTIME_DIR="$xdg_tmp/runtime"
    mkdir -m 700 "$XDG_CONFIG_HOME" "$XDG_RUNTIME_DIR"
    tested=()
    for binding in PySide6 PyQt6; do
        if ! python3 -c "import $binding.QtCore" 2>/dev/null; then
            if [[ -n "${REQUIRE_BINDINGS:-}" ]]; then
                echo "✗ $binding not installed, but REQUIRE_BINDINGS requires it" >&2; status=1
            else
                echo "· $binding not installed: unit tests not run on it"
            fi
            continue
        fi
        tested+=("$binding")
        # QT_FORCE_STDERR_LOGGING: without it Qt sends its offscreen warnings to the system journal
        # (158 lines per run measured at #45 closeout) instead of this terminal
        QT_BINDING="$binding" QT_QPA_PLATFORM=offscreen QT_FORCE_STDERR_LOGGING=1 PYTHONDONTWRITEBYTECODE=1 \
            python3 -m unittest discover -s tests -q \
            || { echo "✗ unit tests failed on $binding" >&2; status=1; }
    done
    [[ ${#tested[@]} -gt 0 ]] || { echo "✗ neither PySide6 nor PyQt6 is installed: unit tests not run" >&2; status=1; }
fi

[[ $status -eq 0 ]] && echo "✓ checks passed (${#py_files[@]} Python, ${#sh_files[@]} shell; tests on: ${tested[*]:-none})"
exit $status
