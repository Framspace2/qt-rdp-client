---
documentLanguage: en
---

# Glossary

One entry per term: definition, boundaries, one resolved ambiguity. Agents write here the moment a term is settled. Vocabulary here is law for all specs, tickets, and code naming. Ship-specific terms only: a concept any sea chart carries does not get an entry.

## Source .rdp
- Definition: the connection file the user selects (typically exported by mstsc / an RDS web feed). Read-only input.
- Boundary: is the user's file on disk, not the session .rdp passed to FreeRDP.
- Avoid: "config", "profile".
- Resolved ambiguity: encoding is UTF-16 when a BOM is present (mstsc output), UTF-8 otherwise — see `read_rdp_lines` in `rdp-launcher.py`.

## Session .rdp
- Definition: a private, temporary copy of the source .rdp with the session overrides applied; created with mode 0600 in `$XDG_RUNTIME_DIR`, deleted when the session ends.
- Boundary: is the only .rdp handed to FreeRDP; is never written back over the source .rdp.
- Avoid: "temp file" (too vague when both files are in play).
- Resolved ambiguity: lifetime ends in `_cleanup`, on normal exit, signal, or failed start.

## Session overrides
- Definition: the .rdp keys the GUI imposes regardless of what the source .rdp says (`session_overrides`): authentication level, FreeRDP auto-reconnect (off, ADR-0009), screen mode, multiple monitors (`use multimon`), dynamic resolution (`dynamic resolution`), clipboard, and drive/media redirection when disabled.
- Boundary: are .rdp keys, not FreeRDP command-line flags (those are built in `_build_args`).
- Resolved ambiguity: when a source key and an override collide, the override wins and the source line is dropped.

## Broker / target server
- Definition: the RDS Connection Broker is the host in `full address`; it redirects the client to the target server (the session host). Redirect targets appear in the FreeRDP log as `TargetNetAddresses[n]`.
- Boundary: the broker and the target server negotiate security separately; a fix for one does not imply the other.
- Resolved ambiguity: "server" alone in docs and tickets means the target server; say "broker" explicitly when meaning the redirecting host.

## Broker reconnect
- Definition: the launcher repeating the Connect on its own after a network drop: FreeRDP starts again from the same source .rdp with the account and password captured at Connect, so the broker hands back the disconnected session (ADR-0009). At most 3 attempts, 5 s apart, form one series.
- Boundary: is the launcher's, not FreeRDP's auto-reconnect (off in the session overrides, because it goes straight to the target server); a drop counts only after a Logon confirmation, with FreeRDP's `Network disconnect!` line, and without a clean exit code (Right Shift+D logs the line too).
- Avoid: "auto-reconnect" for this (that name is FreeRDP's own mechanism).
- Resolved ambiguity: the Disconnect button reads "Stop" while a series waits; it, a manual Connect, or closing the window ends the series.

## Hint
- Definition: a user-facing explanation of a failed session, shown in an inline message above the log pane when the launcher window is restored; the message has no close button and clears on the next Connect (#7). Exit hints map FreeRDP exit codes (`EXIT_HINTS`); log hints map markers in FreeRDP output (`LOG_HINTS`); the UPN hint fires on the Connect account's form plus the attempt's outcome (a `user@domain` name, a broker redirect, a credentials exit; #36), because no log line identifies that failure. A failure with no hint shows `Session failed (code N)` plus the most relevant `ERROR` line in the same place; the log pane keeps the raw output.
- Boundary: a hint explains; it never changes connection behavior.
- Resolved ambiguity: each log hint is shown at most once per connection attempt (`AttemptDigest`).

## Journal line
- Definition: the one line the launcher writes to the system journal (tag `rdp-launcher`) for each connection attempt, a Broker reconnect and a failed start included (ADR-0011, #50): the outcome (`exit=N`, `signal=N`, or `start=failed` when FreeRDP never ran), `errors=` (the `ERRCONNECT_*` / `ERRINFO_*` names, or `-`), then `hints=` (the markers of the Hints that fired).
- Boundary: carries markers only, never the host, the account, the FreeRDP arguments, or a raw output line; those stay in the window's log pane.
- Resolved ambiguity: `hints=` is always the last field and runs to the end of the line, because a marker can contain spaces and commas.
- Avoid: "log" (that is the log pane, which closes with the window).

## Extra arguments
- Definition: the free-text field whose content is split with `shlex` and passed to FreeRDP after every argument the launcher builds, so a value typed there overrides the launcher's own flag for the same option.
- Boundary: travels in `FREERDP_ARGS` like the rest, never on argv; the launcher never fills it in. Its placeholder suggests no `/gfx`, `/rfx`, `/bpp` or `/codec` option, because a plain `/gfx` or `/bpp` turns off FreeRDP's automatic H.264 enable (#49).
- Resolved ambiguity: an `/auth-pkg-list:` typed here replaces the launcher's NTLM list (ADR-0012).

## Follow display
- Definition: the scale setting that passes no `/scale-desktop`, so `sdl-freerdp3` gives each monitor the Windows scale of its Plasma scale; the default after #43 (map #36).
- Boundary: is a per-monitor scale taken from Plasma; a fixed percentage forces one value onto every monitor.
- Avoid: "100" or "100 %" for it (the old spin box used 100 to mean this).
- Resolved ambiguity: on a monitor at 150 % in Plasma, Follow display gives the session 150 %, not 100 %.

## Low bandwidth look
- Definition: the opt-in checkbox that passes `-menu-anims -aero -themes -window-drag` to FreeRDP, trading the Windows look for bandwidth on a slow link (#49); unticked when no choice has been saved, remembered across restarts.
- Boundary: is FreeRDP command-line flags placed before the Extra arguments, not session overrides. The flags travel in `FREERDP_ARGS` beside `/scale-desktop:`, the other display choice passed as a flag, and never touch the source .rdp. It touches no codec.
- Resolved ambiguity: unticked passes none of the four flags, rather than their `+` forms, so the source .rdp's own `disable themes`, `disable menu anims` and similar lines, and FreeRDP's own defaults, still apply.

## Saved password
- Definition: a password the launcher stores in the Secret Service when "Remember password" is ticked, keyed by account `(domain, username)` lowercased (ADR-0004).
- Boundary: belongs to an account, not to a host or a source .rdp; it is written only after the server accepts it and deleted when the server rejects it.
- Avoid: "cached credentials" (suggests FreeRDP or Windows caching).
- Resolved ambiguity: `user@domain.tld` is an account with an empty domain, not the same account as `DOMAIN\user`.
- Indicator: a non-secret QSettings flag per account (`saved_password/<account>`, #24) shows the Password placeholder; it is a hint only, never proof that the wallet holds the entry.

## Logon confirmation
- Definition: a line from FreeRDP's `client_common_save_session_info` (tag required), `Logon Info V1` or `Logon Info V2`, whose username matches the account used at Connect (ADR-0008).
- Boundary: is the only signal that stores a typed password; an exit code, clean or not, never does.
- Avoid: "successful connection" (FreeRDP connects successfully even when a wrong TLS-only autologon lands on the Windows logon screen).
- Resolved ambiguity: the username is compared case-insensitively, the domain is not; for `user@domain.tld` the part before `@` is compared.

## Clean exit
- Definition: a FreeRDP exit code the launcher treats as an intended end of the session (`CLEAN_EXITS`, checked against `sdl-freerdp3` 3.33.1 in #15): 0, 1, 2, 11 (Windows logoff), and 145 (disconnect while connecting, and Right Shift+D).
- Boundary: a clean exit shows no failure message, never starts a Broker reconnect, and never stores a typed password; a kill by a signal is never a clean exit.
- Avoid: "success" (a clean exit says nothing about the logon; that is the Logon confirmation).
- Resolved ambiguity: a clean exit that logged `Network disconnect!` stays clean, because Right Shift+D logs that line too (#26).
