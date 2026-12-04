# ADR-0012: `/auth-pkg-list:!kerberos,!u2u` forces NTLM; the KRB5 environment stays as a backstop

- Status: accepted (implemented in #46)
- Date: 2026-11-29
- Decision ticket: [#44](https://github.com/Framspace2/qt-rdp-client/issues/44), on navigator map [#36](https://github.com/Framspace2/qt-rdp-client/issues/36), from the ruling in [#43](https://github.com/Framspace2/qt-rdp-client/issues/43) (idea 2)
- Related: CLAUDE.md principle "Launch FreeRDP with `KRB5_CONFIG=/dev/null`, `KRB5CCNAME` unset, and stdin closed"; ADR-0004 (lockout)

## Context

The launcher wants NLA to use NTLM: Kerberos cannot work against the broker farm. Until now the only mechanism was the environment (`KRB5_CONFIG=/dev/null`, `KRB5CCNAME` unset), and CLAUDE.md claims it "makes the NTLM fallback immediate".

The research in #44 (FreeRDP 3.33.1 and MIT krb5 1.22.2 source) shows that claim is wrong. The environment does not disable the Kerberos mechanism. FreeRDP's Negotiate SSP still acquires Kerberos credentials twice per NLA handshake (U2U and Kerberos entries), which costs a DNS KDC lookup or, for a UPN with a resolvable suffix, a real AS-REQ to the domain's KDCs. NTLM wins today for the `/u /d:NETBIOS` form only because a single-label realm has no DNS records. With a UPN, a wrong password can produce two bad-password events per attempt instead of one.

`/auth-pkg-list:!kerberos,!u2u` (the external client's choice) makes Negotiate skip both Kerberos entries before libkrb5 is touched. Its failure modes are silent, though: a misspelt name is ignored with a WARN, a positive list does not exclude, and an `/auth-pkg-list:` typed in Extra arguments replaces it.

## Decision

- The launcher passes `/auth-pkg-list:!kerberos,!u2u` in its FreeRDP arguments, on every connection. This is the mechanism that forces NTLM.
- The KRB5 environment (`KRB5_CONFIG=/dev/null`, `KRB5CCNAME` unset) stays, as defence in depth for the cases where the list is not in effect.
- Both `!kerberos` and `!u2u` are required: `!kerberos` alone still runs Kerberos through the U2U entry.

Rejected: list only (drops a free safeguard against the list's silent failures and against the sample config's `default_realm`); environment only (Kerberos is still attempted, and reaches real KDCs for a UPN).

## Consequences

- No Kerberos traffic on the NLA path (broker, redirected connection, Broker reconnect, RD Gateway): no AS-REQ, no extra bad-password events, no DNS wait, no dependence on the farm's DNS or the user's ccache.
- If a server restricts NTLM, a UPN user loses a Kerberos rescue. The principle already rejected Kerberos, so this is accepted.
- At delivery, the CLAUDE.md principle is reworded: the list forces NTLM, the environment is the backstop, and the wrong "makes the NTLM fallback immediate" why goes away. A test asserts the list is present.
- Live confirmation against the farm (`KRB5_TRACE` silent, `Kerberos disabled, skipping` in a DEBUG log, NTLM accepted before and after the redirect) is part of manual acceptance; the open points are listed in #44's Unverified section.
