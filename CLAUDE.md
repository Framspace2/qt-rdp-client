# qt-rdp-client — Agent & Human Shipyard

Qt GUI (`rdp-launcher.py`) that launches FreeRDP 3 sessions from .rdp files, plus a per-user installer (`install.sh`) for KDE Plasma on Arch/CachyOS.

## Project conventions
- English everywhere: code, comments, docstrings, UI strings, log messages, docs. (Why: one language keeps the glossary, tickets, and code naming aligned.)
- Each tool is a single self-contained script using only the Python standard library plus Qt; no packaging, no third-party pip dependencies. (Why: `install.sh` copies the script to `~/.local/bin` and runs it with the system `/usr/bin/python3`; any dependency must be installable with `pacman`.)
- Qt code must run unchanged on both PySide6 and PyQt6: use fully qualified enums (`QProcess.ProcessState.NotRunning`, `QLineEdit.EchoMode.Password`) and only APIs both bindings share. (Why: the import block falls back from PySide6 to PyQt6; a binding-specific call breaks half the installs.)
- A stdlib `unittest` suite lives in `tests/` (no linter yet); `scripts/check.sh` runs it. Minimum check before finishing a change: `scripts/check.sh` exits 0. (Why: it is the same gate the pre-commit hook enforces, so a change that passes it will commit.)

## Architecture principles
- The password never appears on a command line. Pass FreeRDP arguments through the `FREERDP_ARGS` environment variable with `/args-from:env:FREERDP_ARGS`, and mask `/p:` in anything logged. (Why: argv is world-readable via `ps`; this is also why FreeRDP ≥ 3 is required.)
- Never modify the source .rdp; apply GUI choices as session overrides in a session .rdp (0600, in `$XDG_RUNTIME_DIR`) and delete it in `_cleanup`. (Why: the source file belongs to the user and may be re-downloaded from the RDS feed; the session file may hold redirection choices that must not persist.)
- Keep `-multitransport` in the FreeRDP arguments. (Why: with multitransport the RDS broker sends RDSTLS credentials that the target server rejects, and the user lands on the Windows login screen.)
- Keep `authentication level` overridden to `i:2`. (Why: value 0 makes FreeRDP skip server certificate verification entirely.)
- Pass `/auth-pkg-list:!kerberos,!u2u` to force NTLM, and launch FreeRDP with `KRB5_CONFIG=/dev/null`, `KRB5CCNAME` unset, and stdin closed. (Why: the list makes the Negotiate SSP skip both Kerberos entries, so no KDC traffic or extra bad-password events; the KRB5 environment alone does not disable Kerberos, so it stays only as a backstop if the list is not in effect, see ADR-0012; closed stdin makes any FreeRDP prompt fail fast instead of hanging the GUI.)
- New failure explanations go in as hints: `EXIT_HINTS` for an exit code, `LOG_HINTS` for a marker in FreeRDP output, or a predicate on the Connect account and the attempt's outcome when no log line identifies the failure (the UPN hint; GLOSSARY *Hint*). Hints explain failures and leave connection behavior unchanged. (Why: users can then act on a failure without reading the raw FreeRDP log.)

## Shared background
- Glossary: GLOSSARY.md
- Decision records: docs/adr/ — one file per load-bearing decision, numbered `NNNN-<slug>.md`; add the next number when a decision settles. Start with docs/adr/0001-adopt-shipyard-harness.md for why the harness, the hooks, and English-only exist.
- Standards: docs/standards/ — checkable rules with their why; `architecture.md` covers code in `rdp-launcher.py` — read it before changing launcher behavior; `process.md` covers the repository's documents and workflow — read it before editing docs.

## Tools and guardrails
- `scripts/check.sh` — repository checks: Python and shell syntax of every tracked or new script, then the `tests/` suite once per installed Qt binding; a binding it skips is named as "not installed" in its output. Extend it when a linter arrives, so the commit gate picks it up.
- `.github/workflows/check.yml` — GitHub Actions runs `scripts/check.sh` with `REQUIRE_BINDINGS=1` in an Arch Linux container on every pull request, push to `main`, and weekly, so a missing Qt binding fails the run instead of being skipped and an Arch update that breaks the launcher shows up without a commit (ADR-0013). Not enforced for merge: branch protection is unavailable on this plan.
- `scripts/git-hooks/pre-commit` — runs `scripts/check.sh` on every commit. Each clone enables it once with `git config core.hooksPath scripts/git-hooks`; `git commit --no-verify` bypasses it deliberately.
- `scripts/confirm-destructive-git.py` — Claude Code `PreToolUse` hook registered in `.claude/settings.json`: `git push` (including force), `git reset --hard`, `git clean`, and `git branch -d/-D` require explicit human approval. (Why: these lose work or publish history and cannot be undone by the agent.) To disable it, remove the entry from `.claude/settings.json`.

## Agent guide
- Delivery follows the canonical workflow plan → execute → review → verify; `/oh-my-claudecode:launch` is an optional governed delivery pipeline (opt-in, invoke explicitly)
- On term conflicts GLOSSARY.md wins; new terms are recorded the moment they settle
- When a deferred surface first appears (standards, decision records, business knowledge, project skills, the design system), it gets an index section here at the moment it is created — never before
- Issue tracker: GitHub `Framspace2/qt-rdp-client` (issues, comments, labels)
