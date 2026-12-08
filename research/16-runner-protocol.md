# 16 — Runner protocol

**What this is:** the WebSocket contract between JuiceMind and the code runner — the URL, the
handshake, every frame type in both directions, and the container lifecycle behind a
connection.

**Why it matters:** this is the only way to make the platform execute code. Everything in
`research/18`–`research/21` (concurrency, fleet size, RAM) is measured *through* this protocol,
and `tools/gshell.js` — the fastest feedback loop we have — is a thin client for it.

**verified** = executed and observed. **inferred** = deduced, reasoning shown.
All observations live 2026-12-08.

---

## 1. The two runner hosts

| Host | Display | Query params observed |
|---|---|---|
| `wss://code-runner.juicemind.com/` | none (`DISPLAY` unset, `xdpyinfo` fails) | `language, filename, projectId, maximizeWindows, ticket` |
| `wss://code-runner-graphics.juicemind.com/` | `DISPLAY=:1`, X + VNC | `language, filename, projectId, maximizeWindows, enableGraphics, ticket` |

**Verified** — the frontend's own URL, captured by patching `window.WebSocket` before clicking
*Run code*:

```
wss://code-runner-graphics.juicemind.com/?language=python&filename=main.py
  &projectId=<MANGLED>&maximizeWindows=true&enableGraphics=true&ticket=<JWT>
```

The parameter **order** the browser uses is `language, filename, projectId, maximizeWindows,
enableGraphics, ticket`. Order does not matter to the server (`URLSearchParams`).

| Param | Values seen | Meaning |
|---|---|---|
| `language` | `python`, `shell_runner`, `pythonturtle`, … | runner language mode |
| `filename` | `main.py` | file inside the project dir to run |
| `projectId` | mangled id **or the raw ideId** | which project dir to bind |
| `maximizeWindows` | `true` | window-management hint for the graphics container |
| `enableGraphics` | `true` (graphics host only) | asks for the X/VNC stack |
| `ticket` | 2-part token | proof of a fresh `codeRun.mintTicket` |

### `projectId` accepts the raw `ideId` (verified)

Connecting with `projectId=<ideId>` (no mangling) produced a container with the correct
`--bind /mnt/teamsProjects/<mangled>/JuiceMind /root/JuiceMind/project` line — the server
resolves the mangled form itself. The old note in this repo that you "must" pass the mangled id
is wrong. The mangled id is still what the browser sends, and it is what appears inside
`runconf.json` (**verified**).

---

## 2. Handshake (verified, raw socket)

Captured by opening the TLS socket by hand and printing the raw HTTP response:

```
GET /?language=python&filename=main.py&projectId=<id>&maximizeWindows=true&ticket=<JWT> HTTP/1.1
Host: code-runner.juicemind.com
Upgrade: websocket
Connection: Upgrade
Sec-WebSocket-Key: <base64 16 bytes>
Sec-WebSocket-Version: 13
Sec-WebSocket-Protocol: binary
Sec-WebSocket-Extensions: permessage-deflate; client_max_window_bits
Origin: https://play.juicemind.com
```

Response:

```
HTTP/1.1 101 Switching Protocols
sec-websocket-accept: <base64>
sec-websocket-protocol: binary
date: <RFC1123>
server: Google Frontend
traceparent: 00-<32hex>-<16hex>-00
x-cloud-trace-context: <32hex>/<int>
Upgrade: websocket
Connection: Upgrade
```

| Fact | Status |
|---|---|
| 101 Switching Protocols | **verified** |
| `sec-websocket-protocol: binary` | **verified** (client must request it) |
| `permessage-deflate` **not** negotiated | **verified** — we offered it, the server did **not** echo `sec-websocket-extensions`. Earlier notes in this repo claiming "permessage-deflate" are **wrong**; frames are uncompressed. |
| Behind a Google LB | **verified** (`server: Google Frontend`, `traceparent` header) |

**Correction:** `research/03-ws-protocol.md` and the previous version of this file both claimed
permessage-deflate. It is not negotiated.

---

## 3. Frame types

All frames are **JSON text** (WebSocket opcode `0x1`). The first server frame we captured had
the byte prefix `81 40` — FIN + text opcode, 64-byte payload — followed by
`{"type":"TERMINAL_MESSAGE",…}` (**verified** at the byte level).

### Client → server

```json
{"type":"TERMINAL_RESIZE","action":"resize","cols":80,"rows":24}
{"type":"TERMINAL_DATA","data":"ls -la\n"}
```

| Field | Type | Notes |
|---|---|---|
| `type` | `"TERMINAL_RESIZE"` \| `"TERMINAL_DATA"` | **verified** |
| `action` | `"resize"` | present on resize frames |
| `cols`, `rows` | int | terminal size |
| `data` | string | raw PTY bytes; `"\r"` for Enter |

**Gotcha (verified by our own tooling):** the runner PTY **echoes** what you type. `tools/gshell.js`
therefore builds a random sentinel at runtime (`__GSHELL_<12 hex>`) so the echoed command line
cannot be mistaken for the completion marker. If you write your own client, do the same.

### Server → client

```json
{"type":"TERMINAL_MESSAGE","message":"Hello world\r\n"}
{"type":"VNC_DATA","data":"UkZCIDAwMy4wMDgK"}
```

| Field | Type | Notes |
|---|---|---|
| `type` | `"TERMINAL_MESSAGE"` \| `"VNC_DATA"` | **verified** |
| `message` | string | PTY output chunk; contains `\r\n` |
| `data` | string | base64 of raw RFB/VNC bytes |

**VNC_DATA is a full-duplex RFB stream.** The browser is the VNC *client*: it receives the
server's RFB banner and replies with RFB messages of its own over the same `VNC_DATA` frame type.
**Verified** client→server payloads (decoded from base64, raw bytes):

| Bytes | Meaning |
|---|---|
| `52 46 42 20 30 30 33 2e 30 30 38 0a` | `"RFB 003.008\n"` — the client's version reply, byte-identical to the server's banner |
| `01` `01` | SetSecurityType → type 1 (None), then the shared flag |
| `00 00 00 00 20 18 00 01 00 ff 00 ff 00 ff 00 08 10 00 00 00` | SetPixelFormat (20 bytes: bpp 32, depth 24, true-colour, 255/255/255, **shifts 0/8/16**) |
| `02 00 00 15 …` (88 bytes) | SetEncodings — 21 encodings |
| `03 00 00 00 00 00 05 00 02 d8` | FramebufferUpdateRequest — x 0, y 0, **w 1280, h 728** |
| `f8 00 00 00 00 00 00 01 01 01` (145×) | **ClientFence** (type 248) — 10 bytes, the server's congestion ping, answered |
| `96 01 00 00 00 00 05 00 02 d8` | **EnableContinuousUpdates** (type 150) — 10 bytes, carries the screen size (1280×728) |
| `fb 00 03 1b 02 31 …` | **SetDesktopSize** (type 251) — 795×561, flags 1, 0 screens |
| `06 00 00 00 ff ff ff f8 1f 00 00 01 00 00 00 00` | ClientCutText, extended — the clipboard **caps** |
| `06 00 00 00 ff ff ff fc 02 00 00 01` | ClientCutText, extended — the clipboard **request** |

The **shifts** in SetPixelFormat are three **bytes**, not three words: `00 08 10` is red 0, green 8,
blue 16. (An earlier note in this repo read them as 16/8/0, which is wrong.)

**`0xf8` and `0x96` are standard RFB, not platform opcodes.** An earlier note here claimed
otherwise; it was wrong, and the correction is worth keeping because it explains the whole stream.
The platform's browser client is [noVNC](https://github.com/novnc/novnc), and both message types
are in TigerVNC's `common/rfb/msgTypes.h`:

```cpp
const int msgTypeEnableContinuousUpdates = 150;   // client -> server
const int msgTypeClientFence = 248;               // client -> server
const int msgTypeSetDesktopSize = 251;
```

`0x96` is **EnableContinuousUpdates**: type, enable, x, y, w, h — ten bytes, and it carries the
screen size (`96 01 00 00 00 00 05 00 02 d8` = 1280×728; `96 01 00 00 00 00 03 1b 02 31` =
795×561, the canvas's size).

`0xf8` is a **ClientFence**: type, three padding bytes, a flags word, a payload length, the
payload. The bytes above are `f8 | 00 00 00 | 00 00 00 01 | 01 | 01` — flags `0x00000001`
(blockBefore), a one-byte payload, that payload being `0x01`. They are the client's answers to the
server's **congestion-control pings**, which is what makes them so numerous (145 in one session).
The exchange, from TigerVNC's side:

| Step | Message | Bytes | Source |
|---|---|---|---|
| 1 | the client advertises the Fence pseudo-encoding | `SetEncodings` includes −312 | noVNC `core/rfb.js` |
| 2 | the server probes | ServerFence, flags `request` (1<<31), payload `0x00` | `VNCSConnectionST::supportsFence` |
| 3 | the client answers | ClientFence, flags `none`, payload `0x00` | noVNC `_handleServerFenceMsg` |
| 4 | the server pings when the client looks slow | ServerFence, flags `request\|blockBefore`, payload `0x01` | `VNCSConnectionST::fence` / the congestion timer |
| 5 | the client answers | ClientFence, flags `blockBefore`, payload `0x01` | noVNC `_handleServerFenceMsg` |

Step 3's payload `0x00` is the "initial dummy fence" and step 5's payload `0x01` is the pong
(`congestion.gotPong()`), which is how the server measures round-trip time. noVNC filters the
server's flags down to `blockBefore|blockAfter` before echoing, so the client's flags are never
`request`.

**SetDesktopSize is 24 bytes**, not the 8 the header suggests, and the two ends disagree about
what the two bytes after the height mean. noVNC writes flags=1, number-of-screens=0, and then one
screen entry anyway; TigerVNC's `SMsgReader::readSetDesktopSize` reads the byte at offset 6 as the
*screen count* and the byte at offset 7 as padding — the reverse of the spec — so it reads one
screen out of the entry noVNC says it does not have. The two mistakes cancel and the stream stays
in sync. `tools/rfb-decode.py` follows TigerVNC's reading.

**The extended clipboard** (type 6 with a negative length word) and the RFB framing around it are
documented in [25-nested-desktop.md](25-nested-desktop.md#the-clipboard-what-the-platforms-vnc-server-does-with-cut-text).

Server→client VNC frames observed: the banner `UkZCIDAwMy4wMDgK`, a single `0x01` byte, a
`00 00 00` triple, and a SetEncodings+ServerInit blob whose name field is `JuiceMind:1
(JuiceMind)` (**verified**, ASCII visible in the decoded payload).

---

## 4. What the server does with the connection (verified)

Every connection gets a **brand new container**:

| Observation | Evidence |
|---|---|
| distinct `/unixdir/<runHash>` per connection | 3 sequential connections → `iRGWiK`, `hAqeQb`, `gw2_5n` |
| distinct kernel `boot_id` per connection | 3 sequential connections → 3 different boot ids |
| `runconf.json`'s `runHash` == the `/unixdir` name | both `LcNS4y` / `iRGWiK` etc. |

**Consequence:** process state, `/tmp`, and the X server do **not** survive a reconnect. The
*project directory* does, because it is a host bind mount — see `research/22`.

### `runconf.json` (verified, read from inside a live container)

```json
{"runHash":"LcNS4y","projectId":"j6d0282b04a0-b0389-405b0-9a0c08-470118b08763d0",
 "filename":"main.py","language":"shell_runner","extraFiles":[],"stdin":null,
 "executionMode":"interactive","command":null,"debugMode":false,"graphicsMode":true}
```

| Field | Notes |
|---|---|
| `runHash` | 6 chars; also the `/unixdir/<hash>` directory name |
| `projectId` | the **mangled** id |
| `executionMode` | `"interactive"` observed; `"batch"` inferred from `research/05` but **not** observed |
| `graphicsMode` | `true` on the graphics host, `false` on the plain host |
| `stdin`, `command` | `null` for an interactive run |
| `extraFiles` | `[]` |

Mounted read-only at `/tmp/runconf.json` from `/tmp/runconf_<runHash>.json` (**verified** in
`/proc/self/mountinfo`).

### Environment inside the container (verified)

| Item | Value |
|---|---|
| `DISPLAY` | `:1` (graphics host only) |
| `HOME` | `/root` |
| `USER` | `JuiceMind`, uid 1000, gid 1000 |
| `JM_MESSAGING_SOCKET` | `/unixdir/<runHash>/messaging.sock` |
| `JM_BROKER_SOCKET` | `/unixdir/<runHash>/messaging.sock` |
| `PYTHONPATH` | `/usr/local/lib/juicemind-pyshims` |
| `JAVA_HOME` | `/usr/lib/jvm/java-17-openjdk-arm64` |

`NoNewPrivs: 1`, `Seccomp: 2`, `CapEff: 0000000000000000` (**verified** from
`/proc/self/status`). `sudo` is installed and `JuiceMind ALL=(ALL) NOPASSWD:ALL` is written to
`/etc/sudoers.d/JuiceMind`, but `no_new_privs` blocks it from granting anything (**inferred**
from `NoNewPrivs: 1` plus the prompt's own note that sudo is blocked; we did not attempt an
actual sudo escalation).

---

## 5. Reference clients in this repo

| File | Use |
|---|---|
| `lib/juice.js` | `mintTicket`, `runnerUrl`, `runCode` — the plain runner |
| `lib/cli.js` | `node lib/cli.js run --ideId <uuid> [--mangled <pid>]` |
| `lib/pool.js` | `burst()` — N concurrent containers, one project |
| `lib/shard.js` | `shardBurst()` — N concurrent containers across several projects |
| `tools/gshell.js` | shell commands inside the **graphics** container, with a sentinel |
| `tools/juice_client.py` | minimal python WS client scaffold |
| `tools/explore_sandbox.py` | paste-into-`main.py` fact dumper (redacts tokens) |

`lib/juice.js:runCode()` is the smallest useful shape:

```js
ws.send(JSON.stringify({type:'TERMINAL_RESIZE',action:'resize',cols:80,rows:24}));
// then accumulate j.message for every frame with j.type === 'TERMINAL_MESSAGE'
```

---

## 6. Reproduce

### Minimal node client

```js
// node -e '<this>'  (JUICEMIND_TOKEN and the ideId must be in the env)
const t = require('./.work/token.json');
process.env.JUICEMIND_TOKEN = t.token;
const { mintTicket, runnerUrl, runCode } = require('./lib/juice');
(async () => {
  const ticket = await mintTicket(t.ideId);
  const url = runnerUrl({ language:'python', filename:'main.py', projectId:t.ideId, ticket });
  console.log(await runCode({ url, timeoutMs: 15000 }));
})();
```

### Raw handshake (to inspect the 101)

```js
const tls = require('tls'), crypto = require('crypto');
const sock = tls.connect({host:'code-runner.juicemind.com',port:443,servername:'code-runner.juicemind.com'},()=>{
  sock.write(`GET /?${q} HTTP/1.1\r\nHost: code-runner.juicemind.com\r\nUpgrade: websocket\r\n` +
             `Connection: Upgrade\r\nSec-WebSocket-Key: ${crypto.randomBytes(16).toString('base64')}\r\n` +
             `Sec-WebSocket-Version: 13\r\nSec-WebSocket-Protocol: binary\r\n\r\n`);
});
sock.on('data', d => console.log(d.toString().split('\r\n\r\n')[0]));
```

### Capture the browser's own WS URL

```js
// paste into DevTools console on the sandbox page, then click Run code
window.__ws = [];
const O = window.WebSocket;
window.WebSocket = function (u, p) { window.__ws.push(String(u)); return p !== undefined ? new O(u,p) : new O(u); };
window.WebSocket.prototype = O.prototype;
// after clicking Run:
window.__ws.map(u => u.replace(/ticket=[^&]+/, 'ticket=<JWT>'));
```

---

## 7. Gotchas

1. **Every connection is a new container.** Chaining two commands across two WS connections
   loses `/tmp`, processes and the X server. `tools/gshell.js` therefore sends the whole script
   in one base64 blob.
2. **The PTY echoes.** Any completion marker must be generated at runtime, not hard-coded.
3. **One `TERMINAL_DATA` frame per command.** `tools/gshell.js` notes that a single frame is
   reliable while several frames get mangled — commands are base64-encoded into one line.
4. **The runner has no echo of `TERMINAL_MESSAGE` framing other than `message`.** A frame may
   contain several lines; always accumulate.
5. **Use `maxPayload`** large enough for VNC frames — `tools/gshell.js` uses `1 << 24`.
6. **`projectId` may be the raw `ideId`** — the server maps it. `lib/juice.js` still accepts an
   explicit `mangledProjectId` for parity with browser traffic.
7. **The ticket lives 60 s and is reusable.** Mint immediately before connecting. The same
   ticket opened **two** sockets in a row (verified 2026-12-07), so do not design around one-shot
   consumption — but it is bound to one project and it does expire.
8. **The plain host has no `DISPLAY`.** `xdpyinfo` fails with *unable to open display ":1"* —
   that is expected, not a bug in your script.

---

## 8. Open questions

| Question | How to settle it |
|---|---|
| Is there a `batch` `executionMode`, and what submits it? | find a route that accepts `runconf` — no `codeRun.*` mutation exists besides `mintTicket` |
| Does the runner ever reuse a container for a reconnect within a session? | open two sockets and compare `runHash` — we always saw distinct ones |
| What is the `TERMINAL_DATA` framing for the *batch* mode (stdin blob)? | read `research/05` claims against a captured batch run |
| Are there frame types besides `TERMINAL_*` and `VNC_DATA` (exit codes, errors)? | run a program that exits non-zero and dump every frame type |

---

## 9. Cross-links

- `research/13-full-system-map.md` — the runner in the wider system
- `research/14-auth-flow.md` — minting the ticket
- `research/15-api-surface.md` — `codeRun.mintTicket` route
- `research/17-frontend-ide.md` — the browser's side of this protocol
- `research/18-concurrent-vms.md` — how many of these can run at once
- `research/19-fleet-ram.md`, `research/20-fleet-deepdive.md` — where the containers land
- `research/25-nested-desktop.md` — the clipboard, the nested desktop, and the RFB stream end to end
- `tools/rfb-tap.js`, `tools/rfb-decode.py` — capture the RFB stream out of the page and decode it
