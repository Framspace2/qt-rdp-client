# ADR-0010: No session tab over full-screen sessions

- Status: accepted
- Date: 2026-11-29
- Decision ticket: [#30](https://github.com/Framspace2/qt-rdp-client/issues/30), on navigator map [#31](https://github.com/Framspace2/qt-rdp-client/issues/31), from request [#25](https://github.com/Framspace2/qt-rdp-client/issues/25)
- Related: [ADR-0002](0002-sdl-freerdp3-wayland-only.md) (`/floatbar` has no SDL counterpart)

## Context

The request was a small auto-hiding tab at the top of a full-screen `sdl-freerdp3` session, like the Windows connection bar, with Minimize, Window (leave full screen), and Close. It was limited to code inside the launcher (Python + Qt, pacman dependencies), and it had to be a real overlay or nothing.

Research found that two of the three parts work:
- **Overlay** ([#28](https://github.com/Framspace2/qt-rdp-client/issues/28)): a `layer-shell-qt` surface on the `overlay` layer stacks above the full-screen client on KWin 6.8, and `sdl-freerdp3` 3.33.1 does not lock the pointer.
- **Close** ([#29](https://github.com/Framspace2/qt-rdp-client/issues/29)): SIGTERM gives a clean disconnect.

Minimize and Window have no FreeRDP route. They work only through a KWin script that the launcher loads at runtime over D-Bus. The captain ruled that such a script counts as contained in the launcher. When KWin takes the window out of full screen, though, FreeRDP keeps its own full-screen state. The next Right Shift+Enter then does nothing visible, and the hotkey has to be pressed twice.

## Decision

The launcher does not add a session tab. Without a Window action that stays consistent with Right Shift+Enter, the captain judged the tab not worth having (#30). The way back to the local desktop stays as amended in #17: the SDL Right Shift hotkeys.

## Consequences

- No layer-shell dependency, no QML window, and no D-Bus KWin scripting in the launcher.
- This can be revisited if FreeRDP's SDL client follows full-screen changes made by the compositor, or if it gains its own floatbar. Either would remove the stale-state problem, and the #28/#29 findings would still apply.
