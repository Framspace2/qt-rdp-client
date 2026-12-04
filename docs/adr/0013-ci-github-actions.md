# ADR-0013: CI runs `scripts/check.sh` in an Arch Linux container with both Qt bindings required

- Status: accepted (implemented in #57)
- Date: 2026-12-04
- Related: CLAUDE.md convention "Qt code must run unchanged on both PySide6 and PyQt6"; `scripts/check.sh`

## Context

The only gate was the local pre-commit hook, which `git commit --no-verify` bypasses, which each clone must enable, and which skips a Qt binding that is not installed. Pull requests had no check on GitHub. The target is CachyOS, whose packages are Arch rebuilds with the same versions. The repository is private on a plan without branch protection, so no check can be made mandatory for merge.

## Decision

- `.github/workflows/check.yml` runs `scripts/check.sh` on every pull request, on push to `main`, weekly, and on demand, so the CI gate and the local gate are the same script.
- The job runs in the official `archlinux:latest` container and installs both bindings with `pacman -Syu` (partial upgrades are unsupported on Arch), so CI tests the Python and Qt versions CachyOS users run.
- `REQUIRE_BINDINGS=1` makes `scripts/check.sh` fail when a binding is missing instead of skipping it.
- The weekly run catches an Arch update that breaks the launcher without any commit.

Rejected:
- Debian or Ubuntu runners: Ubuntu 24.04 has no PySide6 packages (the first CI run on #57 failed on them), and Debian stable ships an older Qt than Arch, so CI would test a system no user runs.
- pip-installed bindings: break the no-pip convention and test wheels instead of the distribution packages.
- A `cachyos/cachyos` job: not a Docker official image, only a `latest` tag, and the CPU level of its packages is unknown, so it could fail on runner hardware; for a Python script CachyOS's compiler optimisations do not change behaviour. Revisit if an Arch-versus-CachyOS difference ever shows up.
- A pinned dated image tag: reproducible, but would stop testing what a rolling-release user has.

## Consequences

- A check is visible on each PR, but merging stays a manual discipline until branch protection is available (public repository or a paid plan).
- The run is not reproducible: the same commit can pass one week and fail the next because Arch changed. That is the point of the weekly run; the log prints the package versions it tested.
- Local runs are unchanged: without `REQUIRE_BINDINGS` a missing binding is still only reported.
