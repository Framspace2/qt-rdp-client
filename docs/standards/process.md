# Process standards

Checkable rules for the repository's documents and workflow, each with its why. A rule lands here when a delivery's closeout settles it.

## Cite issues and PRs, not commit SHAs

- Rule: tracked documents (`CLAUDE.md`, `GLOSSARY.md`, `docs/`) refer to a change by its issue or PR number (`#16`, `#22`), never by a commit SHA.
- Why: a history rewrite changes every SHA. After the de-identification rewrite (#18), a SHA quoted in `docs/standards/` no longer resolved, while issue and PR numbers survive any rewrite.
- Check: `git grep -nE '\b[0-9a-f]{7,40}\b' -- '*.md' | grep -vE 'https?://|0x'` prints nothing.

## Tests load the launcher through `tests/support`

- Rule: every `tests/test_*.py` module gets the launcher from `tests/support` and never loads `rdp-launcher.py` itself.
- Why: `tests/support` mocks `syslog` and points `XDG_CONFIG_HOME` / `XDG_RUNTIME_DIR` at temp dirs, so a test never writes to the real system journal (ADR-0011), the real QSettings, or the real runtime dir, even when run outside `scripts/check.sh`.
- Check: `grep -L support tests/test_*.py` prints nothing, and `grep -n spec_from_file_location tests/test_*.py` prints nothing.

## Test classes sit above the `__main__` guard

- Rule: in a test module, `if __name__ == "__main__": unittest.main()` is the last statement; every test class is defined above it.
- Why: running the module directly executes `unittest.main()` before Python reaches a class defined below the guard, so those tests silently do not run.
- Check: `for t in tests/*.py; do awk -v f="$t" '/^if __name__ == "__main__"/{g=1} g&&/^class /{print f}' "$t"; done` prints nothing.

