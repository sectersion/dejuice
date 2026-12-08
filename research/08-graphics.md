# Graphics channel

One-line: the extra WebSocket channel that carries an RFB (VNC) stream alongside the terminal frames, used by the turtle/graphics projects.

Why it matters: any project that draws — turtle graphics, `javaswing`, anything with a GUI — needs a display. The platform solves this by running the code in a container that has an X server and a VNC server, and by proxying the VNC protocol over the same JSON socket that carries the terminal. Understanding this channel is what turns "I can run code" into "I can see and drive the GUI".

## Endpoint

```
wss://code-runner-graphics.juicemind.com/?language=<lang>&filename=<file>&projectId=<mangled>&maximizeWindows=true&enableGraphics=true&ticket=<JWT>
```

| Param | Value |
|---|---|
| `enableGraphics` | `true` — **only** on this host |
| everything else | identical to `code-runner.juicemind.com` (see [03-ws-protocol.md](03-ws-protocol.md)) |

The same `codeRun.mintTicket` call serves both hosts.

## Frame multiplexing

The socket carries **two** frame types at once, distinguished by the `type` field:

```json
{"type":"TERMINAL_MESSAGE","message":"~/JuiceMind/project$ "}
{"type":"VNC_DATA","data":"UkZCIDAwMy4wMDgK"}
```

**verified** — a live graphics session emitted exactly one `VNC_DATA` frame (the RFB greeting) plus `TERMINAL_MESSAGE` frames; a client that only handles `TERMINAL_MESSAGE` silently drops the VNC stream, and one that assumes every frame is terminal JSON will crash on the base64 payload.

## RFB handshake, as observed

**verified** live on 2026-12-07 by completing the handshake from a `ws` client. Each step is one `VNC_DATA` frame whose `data` is base64 of the raw RFB bytes:

| # | Direction | Bytes (hex) | Decoded |
|---|---|---|---|
| 1 | S→C | `524642203030332e3030380a` | `RFB 003.008\n` (12 bytes) — version greeting |
| 2 | C→S | `524642203030332e3030380a` | `RFB 003.008\n` — our version reply |
| 3 | S→C | `0101` | 1 security type offered, type `1` = None |
| 4 | C→S | `01` | chosen security type: None |
| 5 | S→C | `00000000` | SecurityResult = OK |
| 6 | C→S | `01` | ClientInit, shared flag = 1 |
| 7 | S→C | 47 bytes (see below) | screen geometry, pixel format, desktop name |

Step 7 verbatim:

```
050002d82018000100ff00ff00ff100800000000000000174a756963654d696e643a3120284a756963654d696e6429
```

Decoded (**inferred**, reasoning below):

| Offset | Bytes | Meaning |
|---|---|---|
| 0–1 | `0500` | width = **1280** (big-endian) |
| 2–3 | `02d8` | height = **728** (big-endian) |
| 4–19 | `2001800 01ff00ff00ff10080000000000000` → `20 18 00 01 00ff 00ff 00ff 10 08 00 00 00 00 00` | RFB pixel format: bpp 32, depth 24, little-endian, true-colour, red/green/blue max 255, shifts 16/8/0 |
| 20–23 | `00000017` | desktop name length = 23 |
| 24–46 | `4a756963654d696e643a3120284a756963654d696e6429` | `JuiceMind:1 (JuiceMind)` |

The reasoning that makes this reading trustworthy rather than a guess: bytes 4–19 are byte-for-byte the RFB `PIXEL_FORMAT` structure (32 bpp / 24 depth / true-colour / 255,255,255 / shifts 16,8,0 — the standard X11 32bpp format); the name length `0x17` = 23 matches the ASCII string that follows exactly; and 1280×728 matches the `tigervncserver -geometry 1280x728` argument seen in the container's launch command (see [09-graphics-stack.md](09-graphics-stack.md)). The geometry is also independently visible via `xdpyinfo` inside the container.

**Note on the framing.** This platform's copy of the server-init does not begin with the RFB message-type byte `0x00`, and the width/height are big-endian here while RFB specifies little-endian. The relay evidently normalises the RFB stream on its way through. Treat step 7 as "platform-specific ServerInit", not as vanilla RFB.

## Client → server input encoding

**verified** for the pointer layout (from the earlier capture of a real click) and **inferred** for keys.

Pointer event — 6 bytes, `base64`d into a `VNC_DATA` frame:

```
05 00 01 53 01 e7   →  type 05, mask 00, x = 0x0153 = 339, y = 0x01e7 = 487
```

i.e. `[type=05][mask][x_hi][x_lo][y_hi][y_lo]`, coordinates big-endian. This is the RFB `PointerEvent` (client→server message type 5) with the platform's one-byte message-type prefix kept in front of it — the native RFB payload is 5 bytes (`mask` + 4 coordinate bytes), the platform sends 6.

| Mask | Meaning |
|---|---|
| `0x00` | move only |
| `0x01` | left button down (inferred from the same capture's press/release pair) |

The captured sample above carries mask `00`; the earlier note labelled it "down" but the byte says move — the mask semantics are inferred, not verified.

Key event — expected 8 bytes, `[type=04][down][pad][pad][keysym×4]`, i.e. the RFB `KeyEvent` (type 4) with the platform prefix. **Not verified**: we sent an 8-byte `04 01 00 00 00 00 00 41` frame and the server neither replied nor errored, so acceptance is unconfirmed.

## What the server does *not* do

**verified**:

- It does **not** answer a `FramebufferUpdateRequest`. We completed the handshake and then sent `SetEncodings(Raw)` + `FramebufferUpdateRequest(0,0,1280,728)` + a pointer event + a key event; the server sent no further `VNC_DATA` frame and stayed silent.
- It does not push an initial framebuffer update. Updates appear to be pushed by the relay when the X server changes (never observed during our sessions, which had no visible activity).

So the channel is usable for *input* (pointer/key → the X server) but the pixel stream is not something we have managed to pull.

## Relationship to the terminal

**verified** — in a `shell_runner` session on the graphics host, the shell prompt and the RFB greeting arrive interleaved on the same socket. `tools/gshell.js` counts `VNC_DATA` frames separately and prints a `[vnc N @Xs]` progress line to stderr so the terminal output is not polluted.

## Evidence

**verified** — the handshake above was replayed on 2026-12-07 from the repo root with a `ws` client that replies to each `VNC_DATA` frame with the next handshake step; the platform answered every step, including the desktop name.

**verified** — the pointer/key frames we sent produced no error frame and no reply; the server simply continued.

**inferred** — that `enableGraphics=true` is what selects the graphics *container* rather than merely enabling a VNC channel on the plain container: the plain container has no `DISPLAY`, no `/tmp/.X11-unix` and no `Xtigervnc`/`websockify` in its launch command, and its `runconf.json` has `graphicsMode:false`, while the graphics container has `graphicsMode:true` and the full X/VNC stack.

**inferred** — that the RFB stream is a genuine proxy to the `Xtigervnc :1` server rather than a synthesised stream, because the handshake, security type (None), geometry and desktop name all match a live `tigervncserver` instance.

## Reproduce

```js
const WebSocket = require('ws');

const GRAPHICS = 'wss://code-runner-graphics.juicemind.com/';
const b64 = (b) => Buffer.from(b).toString('base64');

(async () => {
  const ticket = await mintTicket('<ideId>');           // lib/juice.js
  const q = new URLSearchParams({
    language: 'shell_runner', filename: 'main.py', projectId: '<ideId>',
    maximizeWindows: 'true', enableGraphics: 'true', ticket,
  });
  const ws = new WebSocket(GRAPHICS + '?' + q, { maxPayload: 1 << 24 });
  let step = 0;
  ws.on('open', () => ws.send(JSON.stringify({ type: 'TERMINAL_RESIZE', action: 'resize', cols: 120, rows: 40 })));
  ws.on('message', (d) => {
    const j = JSON.parse(String(d));
    if (j.type === 'VNC_DATA') {
      const raw = Buffer.from(j.data, 'base64');
      console.log('VNC', ++step, raw.length, raw.toString('hex'));
      if (step === 1) ws.send(JSON.stringify({ type: 'VNC_DATA', data: b64(Buffer.from('RFB 003.008\n')) }));
      if (step === 2) ws.send(JSON.stringify({ type: 'VNC_DATA', data: b64(Buffer.from([1])) }));
      if (step === 3) ws.send(JSON.stringify({ type: 'VNC_DATA', data: b64(Buffer.from([1])) }));
      // pointer click at 339,487
      if (step === 4) ws.send(JSON.stringify({ type: 'VNC_DATA', data: b64(Buffer.from([5, 1, 0x01, 0x53, 0x01, 0xe7])) }));
    }
  });
})();
```

`tools/gshell.js` is the ready-made version of this client and also runs shell commands in the same container.

## Gotchas

- **Two frame types, one socket.** Always branch on `j.type` before touching `j.data` / `j.message`.
- **The VNC payload is base64 of raw RFB**, not JSON and not hex. `Buffer.from(j.data,'base64')`.
- **The pointer frame has 6 bytes, not 5.** The platform keeps the RFB message-type byte in front of the payload. A 5-byte native PointerEvent will be mis-parsed.
- **Coordinates are big-endian** in this stream, opposite to the RFB spec — `x = 0x0153` is 339.
- **The server ignores FramebufferUpdateRequests.** Do not build a client that waits for a full-framebuffer pull; nothing comes back.
- **The PTY still echoes everything.** In the graphics container the shell prompt still comes back as `~/JuiceMind/project$` with ANSI colour codes, and typed text is echoed — see [03-ws-protocol.md](03-ws-protocol.md).
- **`enableGraphics` changes the container, not just the socket.** A turtle program on the plain host has no `DISPLAY` at all and fails with `unable to open display ":1"`.
- **The desktop name is `JuiceMind:1 (JuiceMind)`** — display `:1` is the X display the container uses.

## Open questions

- How to pull pixels. The relay may push updates only in response to X server activity; a client that keeps a window open might receive incremental updates we never triggered.
- The exact key-event encoding (8 bytes assumed, not verified) and whether keysyms are sent as-is.
- Whether a pointer event with mask `0x01` is accepted (we only confirmed silence, not effect).
- Whether the same ticket works on both runner hosts.
- Why the ServerInit is missing its type byte and uses big-endian dimensions — a relay quirk worth a second look if pixel work is attempted.

## See also

- [03-ws-protocol.md](03-ws-protocol.md) — the terminal side of the same socket
- [04-container.md](04-container.md) — the container behind the graphics host
- [09-graphics-stack.md](09-graphics-stack.md) — Xtigervnc, fluxbox, websockify, novnc
- [10-baseline.md](10-baseline.md) — the plain-container fact sheet for comparison
- [02-run-flow.md](02-run-flow.md) — minting the ticket both hosts accept
