# Architecture standards

Checkable rules for code in `rdp-launcher.py`, each with its why. A rule lands here when a delivery's closeout settles it.

## Decide on launcher-owned state, not on window state

- Rule: behavior is decided by state the launcher sets itself (flags such as `close_requested`, the FreeRDP `QProcess` state, pending wallet writes). Calls that *set* window state (`showMinimized()`, `showNormal()`, `raise_()`) are fine; reading it back (`isMinimized()`, `windowState()`) to decide what to do is not.
- Why: on Plasma Wayland, KWin does not report minimization back to the client, so `isMinimized()` stays false after the user minimizes. The deferred close in #16 checked it and never fired (repair b66c1d0).
- Check: `grep -nE 'isMinimized|windowState\(' rdp-launcher.py` prints nothing.
