# qt-rdp-client

## Troubleshooting

### The session display freezes

If the session display freezes, turn off AVC444 and keep H.264 in AVC420 mode: type this in Extra arguments.

```
/gfx:AVC420:on,AVC444:off
```

Do not use `/gfx:AVC444:off` alone: it also turns off H.264, RFX and progressive.
