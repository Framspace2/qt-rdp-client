---
documentLanguage: en
---

# Glossary

One entry per term: definition, boundaries, one resolved ambiguity. Agents write here the moment a term is settled. Vocabulary here is law for all specs, tickets, and code naming. Ship-specific terms only: a concept any sea chart carries does not get an entry.

## Source .rdp
- Definition: the connection file the user selects (typically exported by mstsc / an RDS web feed). Read-only input.
- Boundary: is the user's file on disk, not the session .rdp passed to FreeRDP.
- Avoid: "config", "profile".
- Resolved ambiguity: encoding is UTF-16 when a BOM is present (mstsc output), UTF-8 otherwise — see `read_rdp_lines` in `rdp-launcher.py`.

## Session .rdp
- Definition: a private, temporary copy of the source .rdp with the session overrides applied; created with mode 0600 in `$XDG_RUNTIME_DIR`, deleted when the session ends.
- Boundary: is the only .rdp handed to FreeRDP; is never written back over the source .rdp.
- Avoid: "temp file" (too vague when both files are in play).
- Resolved ambiguity: lifetime ends in `_cleanup`, on normal exit, signal, or failed start.

## Session overrides
- Definition: the .rdp keys the GUI imposes regardless of what the source .rdp says (`session_overrides`): authentication level, auto-reconnect (on, max 5 retries), screen mode, clipboard, and drive/media redirection when disabled.
- Boundary: are .rdp keys, not FreeRDP command-line flags (those are built in `_build_args`).
- Resolved ambiguity: when a source key and an override collide, the override wins and the source line is dropped.

## Broker / target server
- Definition: the RDS Connection Broker is the host in `full address`; it redirects the client to the target server (the session host). Redirect targets appear in the FreeRDP log as `TargetNetAddresses[n]`.
- Boundary: the broker and the target server negotiate security separately; a fix for one does not imply the other.
- Resolved ambiguity: "server" alone in docs and tickets means the target server; say "broker" explicitly when meaning the redirecting host.

## Hint
- Definition: a user-facing explanation of a failed session, shown in an inline message above the log pane when the launcher window is restored; the message has no close button and clears on the next Connect (#7). Exit hints map FreeRDP exit codes (`EXIT_HINTS`); log hints map markers in FreeRDP output (`LOG_HINTS`). A failure with no hint shows `Session failed (code N)` plus the most relevant `ERROR` line in the same place; the log pane keeps the raw output.
- Boundary: a hint explains; it never changes connection behavior.
- Resolved ambiguity: each log hint is shown at most once per connection attempt (`AttemptDigest`).

## Saved password
- Definition: a password the launcher stores in the Secret Service when "Remember password" is ticked, keyed by account `(domain, username)` lowercased (ADR-0004).
- Boundary: belongs to an account, not to a host or a source .rdp; it is written only after the server accepts it and deleted when the server rejects it.
- Avoid: "cached credentials" (suggests FreeRDP or Windows caching).
- Resolved ambiguity: `user@domain.tld` is an account with an empty domain, not the same account as `DOMAIN\user`.

## Logon confirmation
- Definition: a `Logon Info V1` or `Logon Info V2` line from `client_common_save_session_info` (its tag is required) in the FreeRDP output (the server's Save Session Info, sent when a Windows user session logs on) whose username matches the account used at Connect (ADR-0008).
- Boundary: is the only signal that stores a typed password; an exit code, clean or not, never does.
- Avoid: "successful connection" (FreeRDP connects successfully even when a wrong TLS-only autologon lands on the Windows logon screen).
- Resolved ambiguity: the username is compared case-insensitively, the domain is not; for `user@domain.tld` the part before `@` is compared.
