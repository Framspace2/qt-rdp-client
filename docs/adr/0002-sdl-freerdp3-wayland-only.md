# ADR-0002: Drive sdl-freerdp3 only, on Plasma Wayland only

- Status: accepted (decision recorded; implementation pending)
- Date: 2026-11-27
- Decision ticket: [#4](https://github.com/Framspace2/qt-rdp-client/issues/4)

## Context

The launcher starts `xfreerdp3`, the FreeRDP X11 client. On KDE Plasma Wayland that client runs through XWayland. When a session drops and FreeRDP auto-reconnect is on, xfreerdp keeps its full-screen window and takes the keyboard and pointer grab back on every focus change or click. The desktop is then effectively locked until the retries end ([#2](https://github.com/Framspace2/qt-rdp-client/issues/2)). The native Wayland client, `wlfreerdp3`, is deprecated upstream. In 3.33.1 it warns at startup: *"As replacement there is a SDL3 based client available."*

## Decision

1. The launcher drives `sdl-freerdp3` (FreeRDP ≥ 3) and no other client. If `sdl-freerdp3` is missing, the launcher reports it and does not connect.
2. The supported desktop is KDE Plasma on Wayland. There is no `xfreerdp3` / XWayland fallback, and X11 sessions are out of scope.
3. Every principle in `CLAUDE.md` carries over unchanged. All three FreeRDP 3 clients accept `/args-from:env:FREERDP_ARGS`, `-multitransport`, and the rest of the launcher's argument set (local parse test on 3.33.1).

## Consequences

- Without a grab, Alt+Tab and Meta stay with KDE. Right Shift+G (`SDL_KeyModMask` + `SDL_Grab`) sends them to Windows on demand. Right Shift+D disconnects. A reconnect shows a dialog the user can abort.
- `find_freerdp()`, the "not found" warning, `install.sh`'s dependency check, `rdp-diag.py`, and the Hint glossary entry all name xfreerdp. Each changes when this decision is implemented.
- `EXIT_HINTS` / `LOG_HINTS` key on xfreerdp exit codes and log markers. Each one has to be checked against sdl-freerdp3 ([#7](https://github.com/Framspace2/qt-rdp-client/issues/7)).
- The xfreerdp floatbar option (`/floatbar:...`) has no SDL counterpart. SDL accepts the flag, but the GUI checkbox loses its purpose.
- Still unverified on this machine:
  - whether sdl-freerdp3 grabs on launch, given the shared `grab-keyboard` default and the .rdp `keyboardhook` key;
  - whether SDL3 picks the native Wayland video driver.

## Rejected alternatives

- **sdl-freerdp3 with an xfreerdp3 fallback**: it would keep a second code path and the XWayland lockup for a setup the only user does not have.
- **xfreerdp3 with `-grab-keyboard -grab-mouse`**: it avoids the grab but stays on the X11 client under XWayland. It also leaves no hotkey to send system shortcuts to Windows.
- **wlfreerdp3**: deprecated upstream in favour of the SDL3 client.
- **Keep xfreerdp3 and rely on a retry cap**: it limits how long the lockup lasts but does not remove it.
