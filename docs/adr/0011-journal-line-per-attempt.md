# ADR-0011: One journal line per connection attempt, markers only

- Status: accepted (implemented in #50)
- Date: 2026-11-29
- Decision ticket: [#43](https://github.com/Framspace2/qt-rdp-client/issues/43), on navigator map [#36](https://github.com/Framspace2/qt-rdp-client/issues/36), from the inventory in [#42](https://github.com/Framspace2/qt-rdp-client/issues/42) (idea 12)
- Related: CLAUDE.md principle "the password never appears on a command line"; glossary *Hint*

## Context

The launcher explains a failed session in its window: a Hint above the log pane, plus the raw FreeRDP output in the pane. Both are gone when the window closes. An external FreeRDP client that connects to the same broker farm writes each session's outcome to the system journal (`logger -t`), so a failure can still be read after the fact.

A persistent log outlives the session and the app, and other local tools can read it. What goes into it is therefore harder to take back than anything shown in the window.

## Decision

The launcher writes **one** line to the system journal per connection attempt, using the stdlib `syslog` module (no new dependency). The line carries only:
- the FreeRDP exit code (or the terminating signal);
- the markers of the Hints that fired;
- the `ERRCONNECT_*` / `ERRINFO_*` names found in the output.

It never carries the host, the account (domain or username), the FreeRDP arguments, the environment, or any raw log line.

## Consequences

- A failure stays diagnosable after the launcher window is closed (`journalctl -t rdp-launcher`), without the journal recording where or as whom the user connected.
- The `/p:` masking rule needs no extension to the journal, because arguments never reach it.
- Correlating a journal line with a specific host means reading the window's log pane during the session. This is the accepted price of the content rule.
- Adding a field later (e.g. the host) is a new decision that amends this ADR, not a delivery detail.

## As delivered (#50)

- Tag: `rdp-launcher` (`APP_NAME`).
- Format: `<outcome> errors=<names or -> hints=<markers>`, where the outcome is `exit=N`, `signal=N`, or `start=failed` (FreeRDP never ran, including a Broker reconnect whose preparation failed). `hints=` is last and runs to the end of the line, because a marker can contain spaces and commas. GLOSSARY *Journal line* holds the vocabulary.
