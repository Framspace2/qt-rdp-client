# qt-rdp-client

## Troubleshooting

### The session display freezes

If the session display freezes, turn off AVC444 and keep H.264 in AVC420 mode: type this in Extra arguments.

```
/gfx:AVC420:on,AVC444:off,RFX:on
```

This changes only AVC444: when Extra arguments has no other `/gfx`, `/rfx` or `/bpp` option, FreeRDP 3 turns on AVC444, H.264 and RFX, and leaves progressive off. A `/gfx:` codec list turns off every codec it does not name, so keep `RFX:on` in the line. For the same reason, do not use `/gfx:AVC444:off` alone: it also turns off H.264 and RFX.
