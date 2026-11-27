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
- Definition: the .rdp keys the GUI imposes regardless of what the source .rdp says (`_session_overrides`): authentication level, screen mode, clipboard, and drive/media redirection when disabled.
- Boundary: are .rdp keys, not FreeRDP command-line flags (those are built in `_build_args`).
- Resolved ambiguity: when a source key and an override collide, the override wins and the source line is dropped.

## Broker / target server
- Definition: the RDS Connection Broker is the host in `full address`; it redirects the client to the target server (the session host). Redirect targets appear in the FreeRDP log as `TargetNetAddresses[n]`.
- Boundary: the broker and the target server negotiate security separately; a fix for one does not imply the other.
- Resolved ambiguity: "server" alone in docs and tickets means the target server; say "broker" explicitly when meaning the redirecting host.

## Hint
- Definition: a user-facing explanation printed as `NOTE:` in the log pane. Exit hints map xfreerdp exit codes (`EXIT_HINTS`); log hints map markers in xfreerdp output (`LOG_HINTS`).
- Boundary: a hint explains; it never changes connection behavior.
- Resolved ambiguity: each log hint is shown at most once per connection attempt (`shown_hints`).

## Negotiation probe
- Definition: in `rdp-diag.py`, a raw X.224 Connection Request sent without credentials to learn which security protocols a host accepts.
- Boundary: performs no login; it is safe to run against production hosts.
