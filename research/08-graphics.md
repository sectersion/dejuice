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
| 7 | S→C | 48 bytes (see below) | ServerInit: screen geometry, pixel format, desktop name |

Step 7 verbatim, taken from a live capture of the platform's own client:

```
00 05 00 02 d8 20 18 00 01 00 ff 00 ff 00 ff 10 08 00 00 00 00 00 00 00 00 17 4a 75 69 63 65 4d 69 6e 64 3a 31 20 28 4a 75 69 63 65 4d 69 6e 64 29
```

Decoded:

| Offset | Bytes | Meaning |
|---|---|---|
| 0 | `00` | message type = **ServerInit** |
| 1–2 | `0500` | width = **1280** (big-endian) |
| 3–4 | `02d8` | height = **728** (big-endian) |
| 5–20 | `20 18 00 01 00ff 00ff 00ff 10 08 00 00 00 00 00` | RFB pixel format: bpp 32, depth 24, big-endian flag 0, true-colour, red/green/blue max 255, **shifts 16/8/0**, 3 padding bytes |
| 21–24 | `00000017` | desktop name length = 23 |
| 25–47 | `4a756963654d696e643a3120284a756963654d696e6429` | `JuiceMind:1 (JuiceMind)` |

The reasoning that makes this reading trustworthy rather than a guess: bytes 5–20 are byte-for-byte the RFB `PIXEL_FORMAT` structure (32 bpp / 24 depth / true-colour / 255,255,255 / shifts 16,8,0 — the standard X11 32bpp format); the name length `0x17` = 23 matches the ASCII string that follows exactly; and 1280×728 matches the `tigervncserver -geometry 1280x728` argument seen in the container's launch command (see [09-graphics-stack.md](09-graphics-stack.md)). The geometry is also independently visible via `xdpyinfo` inside the container.

**There is no platform-specific framing.** An earlier version of this note read the ServerInit as 47 bytes with no message-type byte in front, concluded that the relay "normalises" the RFB stream, and called the big-endian dimensions "opposite to the RFB spec". Both were wrong, and the live capture shows why: the byte was simply dropped from the transcript. **Every integer in RFB is big-endian**, including the framebuffer geometry — the spec says so — and the ServerInit does start with its `0x00` type byte. Nothing is normalised; the relay copies the bytes.

The capture continues past the ServerInit with the server's **first fence**:

```
f8 00 00 00 80 00 00 00 01 00
```

which is a ServerFence (248): three padding bytes, the flags word `80 00 00 00` = `0x80000000` =
`fenceFlagRequest`, a one-byte payload length, and the payload `0x00`. It is the server asking the
client whether it supports fences; see [25-nested-desktop.md](25-nested-desktop.md#the-fences-are-congestion-control).

## Client → server input encoding

**verified** — and it is plain RFB, with no platform prefix and no quirk.

Pointer event — 6 bytes, `base64`d into a `VNC_DATA` frame:

```
05 00 01 53 01 e7   →  type 05, mask 00, x = 0x0153 = 339, y = 0x01e7 = 487
```

i.e. `[type=05][mask][x_hi][x_lo][y_hi][y_lo]`, coordinates big-endian. That is exactly the RFB
`PointerEvent` (client→server message type 5): the type byte, the button mask, and two 16-bit
coordinates. An earlier version of this note called the leading `05` a "platform prefix" and said
the native message is 5 bytes; that was a miscount — the RFB message *is* six bytes.

| Mask | Meaning |
|---|---|
| `0x00` | move only |
| `0x01` | left button down (inferred from the same capture's press/release pair) |

The captured sample above carries mask `00`; the earlier note labelled it "down" but the byte says move — the mask semantics are inferred, not verified.

Key event — 8 bytes, `[type=04][down][pad][pad][keysym×4]`, the RFB `KeyEvent` (type 4). **Not
verified**: we sent an 8-byte `04 01 00 00 00 00 00 41` frame and the server neither replied nor
errored, so acceptance is unconfirmed.

The platform's own client sends both, and the tap decodes them:
`tools/rfb-decode.py` prints every `KeyEvent` and `PointerEvent` in the client's stream.

## What the server does do

**verified** — the server *does* answer `FramebufferUpdateRequest`, and it does push an initial
framebuffer update. The platform's own client asks for one and gets 125 KB of pixels in the first
few seconds.

The earlier claim that it does not — "we completed the handshake and then sent
`SetEncodings(Raw)` + `FramebufferUpdateRequest(0,0,1280,728)` + a pointer event + a key event; the
server sent no further `VNC_DATA` frame and stayed silent" — describes a probe that was never
written. The replay script below sends a version reply, a security choice, a `ClientInit` and a
pointer event, and **nothing else**: no `SetEncodings`, no `FramebufferUpdateRequest`. The prose
and the script did not agree, and the script is what actually ran.

The order a working exchange takes, from the platform's own client:

```
server → client   RFB 003.008\n          (the greeting)
client → server   RFB 003.008\n          (the version reply)
server → client   01 01                  (security types: one, type 1 = None)
client → server   01                     (the security choice)
server → client   00 00 00 00            (SecurityResult = OK)
client → server   01                     (ClientInit, shared)
server → client   00 05 00 02 d8 …      (ServerInit)
client → server   00 00 00 00 …         (SetPixelFormat)
client → server   02 00 00 15 …         (SetEncodings, 21 encodings)
client → server   03 00 00 00 00 00 05 00 02 d8   (FramebufferUpdateRequest, 1280x728)
server → client   00 …                   (FramebufferUpdate, the pixels)
```

Nothing about that is platform-specific. `tools/rfb-decode.py` prints the client's half of it.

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
- **Every integer in RFB is big-endian**, including the framebuffer geometry, the pointer
  coordinates and the pixel format's shifts. `x = 0x0153` is 339 because the *spec* says so.
- **The pointer frame is 6 bytes** — type, mask, x, y — which is what the RFB spec says. There is no
  platform prefix.
- **You have to ask for the pixels.** The server does not push an initial framebuffer update; it
  answers a `FramebufferUpdateRequest`. A client that never sends one sees nothing, which is what
  made an earlier version of this note say the server ignored the request.
- **The PTY still echoes everything.** In the graphics container the shell prompt still comes back as `~/JuiceMind/project$` with ANSI colour codes, and typed text is echoed — see [03-ws-protocol.md](03-ws-protocol.md).
- **`enableGraphics` changes the container, not just the socket.** A turtle program on the plain host has no `DISPLAY` at all and fails with `unable to open display ":1"`.
- **The desktop name is `JuiceMind:1 (JuiceMind)`** — display `:1` is the X display the container uses.
- **The platform's browser client is noVNC**, so the messages on this channel are ordinary RFB:
  `SetEncodings` with 21 encodings, `SetDesktopSize`, `EnableContinuousUpdates` (150),
  `ClientFence` (248) and the extended clipboard. See
  [25-nested-desktop.md](25-nested-desktop.md#the-client-is-novnc).

## Open questions

- ~~How to pull pixels.~~ **Settled.** Ask for them: `SetEncodings` + `FramebufferUpdateRequest`,
  and the server answers with a `FramebufferUpdate`. The platform's own client does exactly this and
  receives 125 KB of pixels. `tools/rfb-tap.js` + `tools/rfb-decode.py` capture it.
- The exact key-event encoding is the standard 8 bytes, but whether the server *acts* on it was
  never confirmed from the outside — the browser's canvas keystrokes are what we know work.
- Whether a pointer event with mask `0x01` is accepted (we only confirmed silence, not effect).
- Whether the same ticket works on both runner hosts.

## See also

- [03-ws-protocol.md](03-ws-protocol.md) — the terminal side of the same socket
- [04-container.md](04-container.md) — the container behind the graphics host
- [09-graphics-stack.md](09-graphics-stack.md) — Xtigervnc, fluxbox, websockify, novnc
- [10-baseline.md](10-baseline.md) — the plain-container fact sheet for comparison
- [02-run-flow.md](02-run-flow.md) — minting the ticket both hosts accept
