# ADR-0001: Adopt the shipyard harness

- Status: accepted
- Date: 2026-11-27

## Context

The repository holds three self-contained tools (`rdp-launcher.py`, `rdp-diag.py`, `install.sh`) whose non-obvious constraints — why the password travels through `FREERDP_ARGS`, why `-multitransport` is mandatory, why Kerberos is disabled — lived only in code comments and in the author's head. Code, comments, and UI strings were written in Italian. Humans and agents both work on the repo, and an agent session starts with no chat history.

## Decision

1. Adopt the drydock shipyard harness: `CLAUDE.md` is the entry point for conventions, principles, and the surface index; `GLOSSARY.md` holds project vocabulary and the document language (`documentLanguage: en`). Every other surface (`docs/standards/`, `docs/business/`, `design-system/`, `.omc/skills/`, `.mcp.json`, `.gitattributes`) is created on first use, not in advance.
2. English is the single language for code, comments, UI strings, log messages, and docs. The existing Italian text was translated with string and comment changes only; Python code tokens are unchanged.
3. Destructive git operations run by an agent (`git push`, `git reset --hard`, `git clean`, `git branch -d/-D`) require explicit human approval, through a Claude Code `PreToolUse` hook in `.claude/settings.json` backed by `scripts/confirm-destructive-git.py`.
4. Every commit passes `scripts/check.sh` through the git `pre-commit` hook in `scripts/git-hooks/` (enabled per clone with `git config core.hooksPath scripts/git-hooks`). The check covers syntax only, because the repo has no test suite or linter.

## Consequences

- A new contributor or agent learns the constraints by reading `CLAUDE.md` and `GLOSSARY.md`, instead of asking.
- The `$HOME/Scrivania` fallback in `install.sh` stays in Italian on purpose: it is the real desktop folder name on Italian systems.
- The guardrail errs toward asking: any command line that contains `git push`, including `echo git push`, triggers an approval prompt.
- The commit gate only catches syntax errors. When tests or linters are added, they go into `scripts/check.sh`, and the gate enforces them with no hook change.
- `core.hooksPath` is local git config, so each new clone has to enable the commit gate by hand.

## Rejected alternatives

- Seeding every surface on day one: empty folders read as adopted surfaces with nothing behind them, and `--check` would audit placeholders.
- Keeping Italian: the glossary, tickets, and code naming would split across two languages.
- A git `pre-push` hook as the only guardrail: it does not cover `reset --hard`, `clean`, or branch deletion, which lose local work.
