# ADR-0008: A typed password is stored only after a Logon confirmation

- Status: accepted
- Date: 2026-11-28
- Amends: [ADR-0004](0004-saved-password-per-account.md), decision 3 (when a typed password counts as accepted); [ADR-0007](0007-exit-132-keeps-saved-password.md) decision 2 no longer governs storing, only deleting
- Decided at: C4 of spec [#12](https://github.com/Framspace2/qt-rdp-client/issues/12), raised by the review of [#16](https://github.com/Framspace2/qt-rdp-client/issues/16)

## Context

ADR-0004 stores a typed password when the session ends "without a credentials-rejected exit code". Implemented literally, that stores a password the server never checked: exits such as 131 or 139–141 (server unreachable) and 145 (connect cancelled) happen before authentication. Even the clean endings 0/2/11 do not prove acceptance: with TLS-only or RDP security FreeRDP sends the password as autologon, and a wrong one lands the user on the Windows logon screen while FreeRDP still counts the connection as successful. This contradicts ADR-0004's own consequence "a typo is never stored" and the Saved password glossary entry ("written only after the server accepts it").

Other FreeRDP-based clients (Remmina `rco_on_connect`, KRDC `RdpSession::State::Running`) save once `freerdp_connect` succeeds, which has the same TLS-only gap. FreeRDP 3.33.1 does expose a stronger signal: when a Windows user session logs on, the server sends a Save Session Info PDU and `client_common_save_session_info` (`client/common/client.c`, not overridden by `sdl-freerdp3`) logs `Logon Info V1 [DOMAIN\user [id]]` or `Logon Info V2 [...]` at INFO, the default level.

## Decision

1. A typed password is stored only when the attempt's output contains a Logon confirmation: a `Logon Info V1` or `Logon Info V2` line from `client_common_save_session_info` (its tag is required) whose username matches the account used at Connect. The match is case-insensitive, the domain is not compared (the server reports the NetBIOS name, the launcher may hold another form), and for `user@domain.tld` the part before `@` is compared.
2. The store happens when the Logon confirmation is seen, not at session end. No exit code alone ever stores a password.
3. Deleting is unchanged: a rejected (134/154/159) or expired (148/149/152) exit deletes the Saved password and clears the field; exit 132 deletes nothing (ADR-0007).

## Consequences

- A typo or an unverified password is never stored, whatever the security protocol.
- A server that never sends Save Session Info (xrdp, some non-Windows hosts), or a session dropped before logon, never gets a password saved: the captain types it again. Raising FreeRDP's log level above INFO (in "Extra arguments") hides the line and has the same effect.
- An account whose logged-on name differs from the typed one (a UPN whose prefix is not the account name) is not saved.
- The rule depends on FreeRDP's log wording; a change there fails safe (nothing stored).
- Storing at the Logon confirmation needs FreeRDP's stdout line-buffered: WLog writes INFO lines to stdout with `fprintf` and no flush, and on a pipe they arrive only when FreeRDP exits. The launcher therefore starts FreeRDP through `stdbuf -oL` (coreutils), which adds nothing secret to argv and leaves the connection unchanged; without `stdbuf` on `PATH` it starts FreeRDP directly and the store falls back to session end (#32). A pseudo-terminal (no `QProcess` support, binding-specific hooks) and `WLOG_APPENDER=FILE` (moves all FreeRDP output off the pipes) were rejected.
- A user-set `WLOG_PREFIX` (or a FreeRDP change to the log prefix) stops the match and nothing is stored (fails safe).
- Wallet operations run one at a time: a store waiting on an unanswered unlock prompt delays later lookups, and closing the window is refused (it minimizes and logs a line) until the write ends; a Connect whose lookup is still waiting behind that write is cancelled; the captain closes again afterwards.

## Rejected alternatives

- **Store on any exit that is not rejected or expired (ADR-0004 as implemented)**: stores passwords the server never checked.
- **Store on clean endings only (0/1/2/11/145)**: 145 can precede authentication, and with TLS-only security every clean ending can follow a wrong password.
- **Store after `freerdp_connect` succeeds (Remmina, KRDC)**: not observable from the launcher at INFO, and blind to TLS-only autologon failures.
- **Logon line without the username match**: would store the launcher's wrong password if someone logs on by hand as another user at the Windows logon screen.
