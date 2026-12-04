# ADR-0013: CI runs `scripts/check.sh` on GitHub Actions with both Qt bindings required

- Status: accepted
- Date: 2026-12-04
- Related: CLAUDE.md convention "Qt code must run unchanged on both PySide6 and PyQt6"; `scripts/check.sh`

## Context

The only gate was the local pre-commit hook, which `git commit --no-verify` bypasses and which skips a Qt binding that is not installed. Pull requests had no check on GitHub. The repository is private on a plan without branch protection, so the check cannot be made mandatory for merge.

## Decision

- `.github/workflows/check.yml` runs `scripts/check.sh` on every pull request and on push to `main`, so the CI gate and the local gate are the same script.
- The workflow installs both bindings with `apt` (system packages, in line with the no-pip convention) and sets `REQUIRE_BINDINGS=1`; `scripts/check.sh` then fails when a binding is missing instead of skipping it.

Rejected: pip-installed bindings (breaks the no-pip convention and tests a different build than the system packages); a Python version matrix (the target is one system `python3`, the runner's is close enough).

## Consequences

- A green check is visible on each PR, but merging stays a manual discipline until branch protection is available (public repository or a paid plan).
- Runner packages come from Ubuntu, the target is Arch: a binding-version difference can pass in CI and fail on Arch, or the reverse.
- Local runs are unchanged: without `REQUIRE_BINDINGS` a missing binding is still only reported.
