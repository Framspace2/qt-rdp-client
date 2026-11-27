# ADR-0007: Exit code 132 does not count as rejected credentials

- Status: accepted
- Date: 2026-11-27
- Amends: [ADR-0004](0004-saved-password-per-account.md), decisions 3 and 4 (which exit codes count as "rejected")
- Decided at: C4 of spec [#12](https://github.com/Framspace2/qt-rdp-client/issues/12), raised by [#15](https://github.com/Framspace2/qt-rdp-client/issues/15)

## Context

ADR-0004 deletes a Saved password when the session ends with a credentials-rejected exit code and listed 132/134/154/159, copied from the xfreerdp hint table. Re-checking the codes against the `sdl-freerdp3` 3.33.1 source (#15) showed that exit 132 (`FREERDP_ERROR_AUTHENTICATION_FAILED`) is also set for failures that say nothing about the password: NLA, RDSTLS, or AAD failing to start, a TLS access-denied alert, and any SPNEGO status FreeRDP does not recognise (`libfreerdp/core/nla.c`, `transport.c`). FreeRDP's own auto-reconnect check for rejected credentials (`client_auto_reconnect_credentials_rejected` in `client/common/client.c`) leaves 132 out as well.

## Decision

1. Exit 132 does not delete the Saved password and does not count as rejected. It gets its own Hint: authentication failed, check username, domain, and password, and read the log for the reason.
2. "Rejected" means exit 134, 154, or 159; "password expired" means exit 148, 149, or 152. Either deletes the Saved password and clears the field (ADR-0004 decision 4), and either blocks storing a typed password (ADR-0004 decision 3).

## Consequences

- A correct Saved password survives an unrelated TLS, RDSTLS, or AAD failure.
- If a wrong password ever surfaces only as 132, it stays saved and is retried on the next Connect. Each retry is a deliberate Connect by the captain, never an unattended loop, and the 132 Hint names the credentials as a possible cause.
- 159 is kept in the rejected set although libfreerdp 3.33.1 never sets it; its meaning fits.

## Rejected alternatives

- **Keep 132 in the rejected set (ADR-0004 as written)**: a correct password would be deleted after a failure unrelated to it, and the captain would retype it for no reason.
- **Parse the log to tell a 132 password failure from other 132 causes**: brittle against FreeRDP log wording, for a case the Hint already explains.
