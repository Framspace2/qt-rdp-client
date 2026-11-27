# ADR-0003: Force a bounded reconnect; the escape stays inside the client

- Status: accepted (decision recorded; implementation pending; hands-on verification moved into delivery acceptance criteria, see [#11](https://github.com/Framspace2/qt-rdp-client/issues/11))
- Date: 2026-11-27
- Decision ticket: [#3](https://github.com/Framspace2/qt-rdp-client/issues/3)

## Context

FreeRDP auto-reconnect is off by default. When it is on, it retries 20 times about 5 s apart. The launcher does not override it, so the source .rdp or the extra-arguments field decides. That is the likely trigger of the full-screen lockup ([#2](https://github.com/Framspace2/qt-rdp-client/issues/2)). The launcher now drives `sdl-freerdp3` only (ADR-0002). By default that client grabs neither keyboard nor pointer. During a reconnect it shows an abortable dialog, and it has a Disconnect hotkey (Right Shift+D).

## Decision

1. The launcher forces auto-reconnect **on, with at most 5 attempts** (about 25 s). It applies this as a session override (`autoreconnection enabled:i:1`, `autoreconnect max retries:i:5`) or as the equivalent `+auto-reconnect /auto-reconnect-max-retries:5` arguments. The source .rdp no longer decides this.
2. The guaranteed escape stays inside the client: the retry cap, the SDL reconnect dialog's Abort, and Right Shift+D. The launcher adds no watchdog, tray icon, or global shortcut, and the Full screen default does not change.

## Consequences

- A short network blip recovers without user action. A lasting outage returns to the launcher after about 25 s.
- When the cap runs out, the exit code and log markers need a hint (the hint lookup is decided in [#7](https://github.com/Framspace2/qt-rdp-client/issues/7)).
- The decision depends on sdl-freerdp3 behavior that has not been tested on this machine yet. [#11](https://github.com/Framspace2/qt-rdp-client/issues/11) turned those checks into acceptance criteria of the delivery that implements this ADR. If delivery finds a grab at launch (the source .rdp sets `keyboardhook:i:2`), or an unreachable dialog or hotkey during retries, #3 reopens.

## Rejected alternatives

- **No auto-reconnect** (`autoreconnection enabled:i:0`): nothing can loop, but every short blip ends the session.
- **Leave it to the .rdp**: this is the status quo and the likely cause of the lockup.
- **Launcher watchdog, global shortcut or tray icon, windowed by default**: they add code and dependencies for a case the in-client escapes already cover. They come back only if #11 disproves those escapes.
