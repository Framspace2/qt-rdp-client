# ADR-0004: Saved password is opt-in, keyed per account, and deleted on rejection

- Status: accepted (decision recorded; implementation pending; Secret Service client: [ADR-0005](0005-secret-tool-as-secret-service-client.md); exit 132 no longer counts as rejected: amended by [ADR-0007](0007-exit-132-keeps-saved-password.md); decision 3 (when a password counts as accepted) replaced by [ADR-0008](0008-store-only-after-logon-confirmation.md))
- Date: 2026-11-27
- Decision ticket: [#6](https://github.com/Framspace2/qt-rdp-client/issues/6)

## Context

The launcher persists the last username and domain in QSettings and never the password, so the captain retypes it on every connection. [#5](https://github.com/Framspace2/qt-rdp-client/issues/5) showed the Secret Service can hold it without the password reaching argv or env. On this machine KWallet serves the Secret Service, but no PAM module unlocks it at login: the first wallet read after each login shows an unlock prompt. Repeated retries with a stale password count toward a domain account lockout.

## Decision

1. Saving is opt-in through a "Remember password" checkbox whose state persists in QSettings.
2. An entry is keyed by account, `(domain, username)` lowercased. `DOMAIN\user` splits into that pair; `user@domain.tld` stays whole as the username with an empty domain.
3. A password is written only after it is accepted: the session ends without a credentials-rejected exit code (132/134/154/159) or the password-expired hint.
4. A saved password that is rejected or expired is deleted, the field is cleared, and the next attempt needs a typed password.
5. Connecting with the checkbox unticked deletes the account's entry; there is no other forget control.
6. The wallet is read only at Connect, when the box is ticked and the field is empty. A cancelled unlock prompt or failed read falls back to typing.

## Consequences

- One domain password change is entered once and applies to every host.
- The launcher never triggers an unlock prompt on start; at most one prompt per login, at Connect.
- A typo is never stored, and a stale password never retries by itself.
- A dismissed unlock prompt and "no entry" behave the same, so the #10 client choice is not constrained by telling them apart.

## Rejected alternatives

- **Key per host or per .rdp file**: a domain password change would leave every other entry stale; renaming or re-downloading the .rdp would lose the link.
- **Always save / save at launch**: stores typos and passwords the server rejects.
- **Keep a rejected password**: invites unattended retries toward an account lockout.
- **Fill the field when the account is known**: an unlock prompt would appear the moment the launcher opens.
- **Separate Forget button**: a second control for what unticking plus Connect already does.
