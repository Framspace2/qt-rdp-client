# ADR-0006: The repo stays private, but company names are removed from the tree and the history

- Status: accepted (tree de-identified in the spec #12 delivery; history rewrite and force-push pending in #18)
- Date: 2026-11-27
- Decision ticket: [#9](https://github.com/Framspace2/qt-rdp-client/issues/9)

## Context

Part (e) of the map's destination ([#1](https://github.com/Framspace2/qt-rdp-client/issues/1)) is to remove personal and company data from the repo. As of 2026-11-27, an organization name and an internal hostname appear in three places in the working tree: the domain placeholder and the FQDN comment in `rdp-launcher.py`, and a usage example in `rdp-diag.py`. Both existing commits contain them too. Both commits are authored with the captain's personal e-mail address. The repository is private.

## Decision

1. The repository stays private. Going public is out of scope.
2. "Generic" covers the working tree **and** the git history. The organization name and the internal hostname are replaced with neutral examples in the tree, and every existing commit is rewritten so that no revision contains them. The rewritten branch then replaces the remote with a force-push.
3. Commit author identity stays as it is (personal address). It is not rewritten, and future commits keep it.

## Consequences

- [#8](https://github.com/Framspace2/qt-rdp-client/issues/8) deletes `rdp-diag.py`, so its occurrence leaves the tree with that file. The history rewrite still has to cover it in old revisions.

- Every existing commit hash changes. Other clones have to be re-cloned or hard-reset to the rewritten remote. Force-push and `reset --hard` go through the `confirm-destructive-git.py` approval hook.
- The rewrite must run after the pending ADR and glossary work is committed, or that work is rewritten together with it, so nothing is left on the old history.
- Because the repo stays private, existing issues and comments on the tracker are not scrubbed. The map's standing rule (no company names, hostnames, domains, or personal data in tickets) still applies to everything new.
- The personal e-mail address remains in commit metadata. That is accepted while the repo is private.

## Rejected alternatives

- **Clean only the working tree**: the names would stay in the history, which is still part of the repo.
- **Squash into one fresh root commit**: also clean, but it throws away the commit history that a targeted rewrite keeps.
- **Switch to a GitHub noreply author address**: not needed while the repo stays private.
