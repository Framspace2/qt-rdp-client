#!/usr/bin/env python3
"""Claude Code PreToolUse hook: ask for explicit approval before destructive git commands.

Reads the hook payload (JSON) on stdin. When the Bash command contains
git push, git reset --hard, git clean, or git branch -d/-D/--delete, it prints
a "permissionDecision: ask" so a human must approve the call. Any other
command produces no output and proceeds normally.

Registered in .claude/settings.json; remove that entry to disable it.
"""
import json
import re
import shlex
import sys

# git global options that consume the next token as their value
GLOBAL_OPTS_WITH_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace"}


def git_invocations(command: str):
    """Yield (subcommand, args) for every `git ...` in a shell command line."""
    for segment in re.split(r"&&|\|\||[;|\n]", command):
        try:
            tokens = shlex.split(segment)
        except ValueError:
            tokens = segment.split()
        while "git" in tokens:
            tokens = tokens[tokens.index("git") + 1:]
            i = 0
            while i < len(tokens) and tokens[i].startswith("-"):
                i += 2 if tokens[i] in GLOBAL_OPTS_WITH_VALUE else 1
            if i < len(tokens):
                yield tokens[i], tokens[i + 1:]
            tokens = tokens[i + 1:]


def destructive_reason(sub: str, args: list[str]) -> str | None:
    if sub == "push":
        forced = any(a in ("-f", "--force") or a.startswith(("--force-with-lease", "+"))
                     for a in args)
        return "git push --force rewrites remote history" if forced \
            else "git push publishes commits to the remote"
    if sub == "reset" and "--hard" in args:
        return "git reset --hard discards uncommitted changes"
    if sub == "clean" and not any(a in ("-n", "--dry-run") for a in args):
        return "git clean deletes untracked files"
    if sub == "branch" and any(a in ("-d", "-D", "--delete") or
                               (re.fullmatch(r"-[a-zA-Z]+", a) and "d" in a.lower())
                               for a in args):
        return "git branch -d/-D deletes a branch"
    return None


def main():
    try:
        payload = json.load(sys.stdin)
    except json.JSONDecodeError:
        return
    command = payload.get("tool_input", {}).get("command", "")
    reasons = [r for sub, args in git_invocations(command)
               if (r := destructive_reason(sub, args))]
    if reasons:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "ask",
            "permissionDecisionReason":
                "Destructive git operation needs explicit approval: " + "; ".join(reasons),
        }}))


if __name__ == "__main__":
    main()
