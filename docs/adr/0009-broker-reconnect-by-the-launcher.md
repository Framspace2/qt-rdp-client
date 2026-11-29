# ADR-0009: The launcher reconnects through the broker; FreeRDP auto-reconnect is off

- Status: accepted (decisions 2–3 amended 2026-11-29, #26; see the Amendment)
- Date: 2026-11-28
- Supersedes: [ADR-0003](0003-bounded-reconnect-in-client-escape.md), decision 1 (FreeRDP auto-reconnect on, at most 5 attempts). Decision 2 (no watchdog, tray icon, or global shortcut) still holds.
- Decision ticket: [#22](https://github.com/Framspace2/qt-rdp-client/issues/22), found during the acceptance of spec [#12](https://github.com/Framspace2/qt-rdp-client/issues/12) ([#17](https://github.com/Framspace2/qt-rdp-client/issues/17))

## Context

FreeRDP's auto-reconnect (`rdp_client_reconnect` in FreeRDP 3.33.1) goes straight to the target server the broker redirected to. It returns to the broker only for RDSTLS one-time-token redirects, which do not apply here. During acceptance, every attempt was reset by the target server about 330 ms after the Client Info PDU. The captain confirmed from earlier experience that this farm accepts a session only through the broker, so the direct-host experiment planned in #22 was not run. With ADR-0003's cap, a lost network cost about 78 s of retries that could not succeed. The first connect works, and so does a manual Connect after a drop: it goes through the broker, and the broker hands back the disconnected session, which the server keeps.

`client_auto_reconnect_ex` (`client/common/client.c`) logs `Network disconnect!` at INFO when the transport drops and the server sent no error info (Right Shift+D logs it too; see the Amendment). It does this before it checks whether auto-reconnect is on, so the line also appears when auto-reconnect is off.

## Decision

1. The session overrides turn FreeRDP auto-reconnect off (`autoreconnection enabled:i:0`).
2. The launcher repeats the Connect itself (a broker reconnect): it starts FreeRDP again from the same source .rdp, with the same account and password. A drop starts a series when the attempt had a Logon confirmation and its output contains the `[client_auto_reconnect_ex]: Network disconnect!` line (the function tag is required), and it did not end with a clean exit code (0, 1, 2, 11, 145).
3. Within a series, an attempt that fails with that line or with a network exit code (139, 140, 141, 147) leads to the next attempt. Credentials rejected or expired, a signal, a clean exit code (including Right Shift+D, 145, and a logoff) even with that line, or any other exit ends the series. An attempt with a Logon confirmation starts a new series.
4. A series makes at most 3 attempts, 5 s apart. While it waits, the launcher window comes back with a message showing the attempt number, and a Stop button (Disconnect, relabeled) ends the series. A manual Connect or closing the window also ends it. When the last attempt fails, the message says the reconnections failed.
5. The password stays in launcher memory from Connect until the series ends, so it is never on a command line and never in the wallet unless ADR-0008 already stored it. A broker reconnect never writes the Saved password; a rejected or expired exit still deletes it (ADR-0007).
6. The launcher always passes `-sdl-connection-dialog`, which turns off sdl-freerdp3's connection dialog (progress and errors). After an error that dialog stays open about 15 s and closes by itself, and sdl-freerdp3 exits only after it closes: in acceptance every broker reconnect started about 20 s after the drop instead of 5 s. This reverses the choice in [#7](https://github.com/Framspace2/qt-rdp-client/issues/7) (AC4.6) to keep SDL's own dialogs. That choice protected the reconnect dialog's Abort, which decision 1 already removed. The launcher's inline message explains the failure instead.

## Consequences

- A short outage recovers in about 5 s plus connect time after FreeRDP notices the drop. A lasting outage returns to the launcher after 3 failed attempts, about 15 s plus their connect timeouts.
- The full-screen window closes and reopens on each attempt. Between attempts the launcher window is the escape (Stop). During an attempt, Right Shift+D and the launcher's Disconnect remain. The SDL reconnect dialog no longer appears, so #3 does not reopen.
- No progress window appears while a session connects; the launcher's log shows the attempt. The dialog size problem in [#21](https://github.com/Framspace2/qt-rdp-client/issues/21) no longer applies to the connection dialog.
- A drop before the Logon confirmation (during startup) is not retried. Neither is a server-initiated disconnect, because the server then sends error info and FreeRDP does not log `Network disconnect!`.
- The rule depends on FreeRDP's log wording. If it changes, it fails safe: no automatic reconnect, and the user presses Connect.
- Hands-on acceptance (`sudo ss -K`, 2026-11-28) confirmed the rule: with the default log level the `Network disconnect!` line appears, a drop exits with 147, an attempt without network (name not resolved) exits with 140, and the broker hands back the same session (same LogonId). A code outside the list ends the series early, which fails safe.
- Options changed in the window between attempts (scale, certificate, extra arguments) apply to the next attempt. The account does not change: it is the one captured at Connect.

## Rejected alternatives

- **Keep FreeRDP auto-reconnect, shorter cap**: on this farm it can never succeed; it only delays the return to the launcher.
- **Auto-reconnect off, manual Connect only**: works, but every blip needs the user. The captain asked for the same path, done automatically.
- **Enable broker reconnect inside FreeRDP**: no setting does this in 3.33.1. It would need an upstream change.
- **Keep the connection dialog, accept about 20 s per attempt**: every reconnect, and every failed attempt, waits for the dialog's timeout.
- **Keep the connection dialog, terminate the client on `Network disconnect!`**: the first reconnect is fast, but failed attempts still wait for the dialog, and a launcher-sent signal would have to stop ending the series.

## Amendment 2026-11-29 (#26)

Acceptance run 2 showed that Right Shift+D also logs `[client_auto_reconnect_ex]: Network disconnect!` before exiting with 145, so the line alone counted the hotkey as a drop and every Right Shift+D reconnected. Decisions 2 and 3 now require that the attempt did not end with a clean exit code. Exit 0 is included: no drop has been seen to exit 0 (drops exit 147), and not reconnecting is the fail-safe side.
