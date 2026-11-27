# ADR-0005: The launcher reaches the Secret Service through `secret-tool`

- Status: accepted (decision recorded; implementation pending)
- Date: 2026-11-27
- Decision ticket: [#10](https://github.com/Framspace2/qt-rdp-client/issues/10)
- Builds on: [ADR-0004](0004-saved-password-per-account.md) (what is remembered, and when)

## Context

ADR-0004 makes the launcher look up, save, and delete one password per `(domain, username)` in the Secret Service (KWallet's `ksecretd` on this machine). [#5](https://github.com/Framspace2/qt-rdp-client/issues/5) found three clients that keep the password off argv and env: QtDBus directly, `secret-tool` (from `libsecret`) driven through `QProcess`, and `python-secretstorage`. The project allows only the standard library plus Qt, any dependency must come from `pacman`, and the same code must run on PyQt6 and PySide6.

## Decision

1. The launcher calls `secret-tool` through `QProcess`: `lookup`, `store`, and `clear` (the ADR-0004 operations).
2. The password travels only on the child's stdin (`store`) or stdout (`lookup`), never on argv or env.
3. Lookup attributes are the ADR-0004 account key plus an app-specific attribute, so `store` replaces the entry instead of adding a duplicate.
4. `libsecret` becomes a declared runtime dependency, checked by `install.sh` like the other `pacman` packages.

## Consequences

- No new package on this machine (`libsecret` is already installed), and no binding-specific code: `QProcess` behaves the same on PyQt6 and PySide6.
- Transfer encryption (DH/AES) and the wallet unlock prompt are handled by libsecret, not by the launcher.
- The attribute values (domain and username, never the password) are visible in `ps` while `secret-tool` runs.
- A dismissed unlock prompt and "no entry" look the same to the launcher. ADR-0004 already treats both as "type the password", so only the message text could differ.

## Rejected alternatives

- **QtDBus directly**: transfer is `plain` because standard library + Qt has no AES, the launcher would have to implement the unlock prompt itself, and PySide6 marshalling is untested.
- **`python-secretstorage`**: adds three `pacman` packages (`python-secretstorage`, `python-jeepney`, `python-cryptography`), and its blocking prompt API would have to be kept off the GUI thread.
