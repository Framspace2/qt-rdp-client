# Process standards

Checkable rules for the repository's documents and workflow, each with its why. A rule lands here when a delivery's closeout settles it.

## Cite issues and PRs, not commit SHAs

- Rule: tracked documents (`CLAUDE.md`, `GLOSSARY.md`, `docs/`) refer to a change by its issue or PR number (`#16`, `#22`), never by a commit SHA.
- Why: a history rewrite changes every SHA. After the de-identification rewrite (#18), a SHA quoted in `docs/standards/` no longer resolved, while issue and PR numbers survive any rewrite.
- Check: `git grep -nE '\b[0-9a-f]{7,40}\b' -- '*.md' | grep -vE 'https?://|0x'` prints nothing.
