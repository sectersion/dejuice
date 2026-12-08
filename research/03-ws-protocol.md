# Code-runner WebSocket protocol

One-line: the framing of the JuiceMind terminal socket — handshake, JSON frame types in both directions, close codes, and the quirks that break naive clients.

Why it matters: this socket is the only way to run code and to talk to a live container. `lib/juice.js runCode`, `lib/pool.js burst`, `lib/shard.js shardBurst` and `tools/gshell.js` are all thin wrappers over what is written here.

Two hosts speak it: `code-runner.juicemind.com` (terminal only) and `code-runner-graphics.juicemind.com` (terminal + VNC channel, see [08-graphics.md](08-graphics.md)).

## Endpoint

```
wss://code-runner.juicemind.com/?language=<lang>&filename=<file>&projectId=<mangled>&maximizeWindows=true&ticket=<JWT>
wss://code-runner-graphics.juicemind.com/?language=<lang>&filename=<file>&projectId=<mangled>&maximizeWindows=true&enableGraphics=true&ticket=<JWT>
```

**verified** query parameters:

| Param | Type | Required | Notes |
|---|---|---|---|
| `ticket` | string | yes | JWT from `codeRun.mintTicket`, ~60 s TTL |
| `language` | string | yes | `python`, `shell_runner`, `pythonturtle`, `java`, `javaswing`, `nodejs`, `deno`, `c`, `cplusplus`, `csharp`, `blockpython`, `kareljrobot`; unknown values → `Unsupported language` |
| `filename` | string | yes | entry file; `main.py` in our sandbox |
| `projectId` | string | no | ignored by the server (the ticket selects the project) |
| `maximizeWindows` | `true` | no | present in every browser capture; effect unverified |
| `enableGraphics` | `true` | no | graphics host only; selects the VNC-enabled container |

## Handshake

**verified** by raw TLS handshake on 2026-12-07 (`tls.connect` + manual `GET`):

```
GET /?language=python&filename=main.py&projectId=<mangled>&maximizeWindows=true&ticket=<JWT> HTTP/1.1
Host: code-runner.juicemind.com
Upgrade: websocket
Connection: Upgrade
Sec-WebSocket-Key: <b64 16 bytes>
Sec-WebSocket-Version: 13
Sec-WebSocket-Protocol: binary
Sec-WebSocket-Extensions: permessage-deflate
Origin: https://play.juicemind.com
```

```
HTTP/1.1 101 Switching Protocols
sec-websocket-accept: <...>
sec-websocket-protocol: binary
date: ...
server: Google Frontend
x-cloud-trace-context: 2d9187d8b932ba265c305590620966ec/12583766321182897239
traceparent: 00-2d9187d8b932ba265c305590620966ec-aea284cc26a17457-00
Upgrade: websocket
Connection: Upgrade
```

| Claim | Status |
|---|---|
| `101 Switching Protocols` | **verified** |
| `sec-websocket-protocol: binary` echoed when offered | **verified** |
| `permessage-deflate` negotiated | **refuted** — no `sec-websocket-extensions` header comes back, even when the client offers it. Earlier notes claiming permessage-deflate were a DevTools artifact |
| Server is a Google Front End / GKE or Cloud Run front door | **verified** (headers `server: Google Frontend`, `x-cloud-trace-context`, `traceparent`) |

## Frame types

Every application frame is a **text** frame containing a JSON object with a `type` discriminator.

Client → server:

```json
{"type":"TERMINAL_RESIZE","action":"resize","cols":80,"rows":24}
{"type":"TERMINAL_DATA","data":"h"}
{"type":"TERMINAL_DATA","data":"\r"}
```

Server → client:

```json
{"type":"TERMINAL_MESSAGE","message":"Hello world\r\n"}
{"type":"VNC_DATA","data":"<base64 RFB bytes>"}
```

| Type | Direction | Payload field | Meaning |
|---|---|---|---|
| `TERMINAL_RESIZE` | C→S | `action`:"resize", `cols`, `rows` | resize the pty |
| `TERMINAL_DATA` | C→S | `data` | raw stdin bytes for the pty (`"\r"` = Enter) |
| `TERMINAL_MESSAGE` | S→C | `message` | pty output chunk |
| `VNC_DATA` | both | `data` | base64 RFB bytes (graphics host only) |

No other `type` values were ever observed. There is no `RUN`/`EXEC`/`START` frame and no `EXIT` frame — the runner starts the program itself as soon as the socket is up.

## Close codes and errors

**verified** on 2026-12-07:

| Situation | Result |
|---|---|
| Bad/expired ticket | socket closes with **1008** (policy violation), no frames |
| Unknown language | one frame `{"type":"TERMINAL_MESSAGE","message":"Unsupported language\r\r\n"}`, then close |
| Normal run finished | **no** close from the server; the socket stays open until the client closes it |
| Client closes | server-side close code 1005 (no status) as seen by `ws` |

## Behaviour of the two language modes

**verified**:

```
language=python      filename=main.py    → the file is fetched from the filestore and executed on connect
language=shell_runner filename=main.py    → interactive bash in ~/JuiceMind/project, prompt:
                                             \u001b[1;34m~/JuiceMind/project\u001b[0m$ 
```

The prompt string comes from `/tmp/cyber_bashrc`, which the runner writes into the container:

```sh
export PS1='\[\033[1;34m\]\w\[\033[0m\]\$ '
export TERM=xterm-256color
export CLICOLOR=1
alias ls='ls --color=auto'
alias grep='grep --color=auto'
```

`shell_runner` works on the plain `code-runner` host too — the graphics host is not required for a shell.

## Evidence

**verified** — reproduced 2026-12-07 from the repo root:

- Plain host, `language=python`: 11 `TERMINAL_MESSAGE` frames carrying the stdout of `main.py`; frame types counted as `{"TERMINAL_MESSAGE":11}` — no other type.
- Plain host, `language=shell_runner`: first frames `"\u001b[?2004h"` (bracketed paste on) then the prompt.
- Graphics host: first frame is `{"type":"VNC_DATA","data":"UkZCIDAwMy4wMDgK"}` (base64 of `RFB 003.008\n`), interleaved with terminal frames.
- Two separate `TERMINAL_DATA` frames (`echo FRAME1\n`, `echo FRAME2\n`) both landed and executed; a single frame containing two commands also worked.
- Pointer and key frames sent to the graphics host produced no error frame and no reply (see [08-graphics.md](08-graphics.md)).

**inferred** — that `TERMINAL_RESIZE` actually changes the pty geometry. The frame is accepted and the shell re-wraps differently in the browser, but we did not measure the resulting pty size from inside the container.

## Reproduce

Frame-by-frame dump, both directions:

```js
const WebSocket = require('ws');
const juice = require('./lib/juice');
process.env.JUICEMIND_TOKEN = '<JWT>';

(async () => {
  const ticket = await juice.mintTicket('<ideId>');
  const url = juice.runnerUrl({
    language: 'shell_runner', filename: 'main.py',
    projectId: '<ideId>', ticket,
  });
  const ws = new WebSocket(url, { maxPayload: 1 << 24 });
  ws.on('open', () => ws.send(JSON.stringify({ type: 'TERMINAL_RESIZE', action: 'resize', cols: 120, rows: 40 })));
  ws.on('message', (d) => console.log('<<', String(d).slice(0, 300)));
  ws.on('close', (c) => console.log('close', c));
  setTimeout(() => ws.close(), 12000);
})();
```

Python equivalent:

```python
import asyncio, json, urllib.parse, websockets

url = "wss://code-runner.juicemind.com/?" + urllib.parse.urlencode({
    "language": "python", "filename": "main.py",
    "projectId": "<mangled>", "maximizeWindows": "true", "ticket": "<JWT>"})

async def main():
    async with websockets.connect(url, max_size=1 << 20) as ws:
        await ws.send(json.dumps({"type": "TERMINAL_RESIZE", "action": "resize", "cols": 72, "rows": 32}))
        async for m in ws:
            print(repr(m))

asyncio.run(main())
```

## Gotchas

- **The PTY echoes everything you type.** Whatever you send in a `TERMINAL_DATA` frame comes back in `TERMINAL_MESSAGE` before the program's own output. Never treat echoed text as program output — filter by the prompt, or send a unique marker.
- **Newlines arrive as `\r\r\n`, not `\r\n`.** The pty echoes `\r` and the runner appends `\n`; strip `\r` before comparing output to an expected string.
- **Send your command in one `TERMINAL_DATA` frame.** `tools/gshell.js` base64-encodes the whole script into a single frame and writes it to `/tmp/probe.sh` — that is deliberate: multiple frames have been observed mangled. Our 2026-12-07 re-test sent two short frames and both landed, but the single-frame method has no counter-example, so keep it.
- **A large payload is a single frame.** The base64 blob for a multi-KB script is one `TERMINAL_DATA` frame; `maxPayload` on the client must be raised (`1 << 24` in `tools/gshell.js`).
- **There is no exit signal.** A finished program leaves the socket open and silent. Close on a timer; `lib/juice.js runCode` does exactly that (`timeoutMs`, default 15 s).
- **`SEC_WEBSOCKET_PROTOCOL` is optional but supported.** `ws` and `websockets` both work without it; the server echoes `binary` if you ask.
- **Do not enable `permessage-deflate` expectations.** The server never negotiates it; a client that requires the extension would fail the handshake.
- **Every socket gets its own container.** Two sockets never share a filesystem or a pty (verified: distinct `/unixdir/<runHash>` ids and distinct pid 1).

## Open questions

- The precise effect of `maximizeWindows` on the graphics host (window placement vs. pty size).
- Whether `TERMINAL_DATA` accepts binary payloads (a `data` field that is base64 vs. raw text) for non-UTF8 input.
- Whether the server ever sends a frame type other than `TERMINAL_MESSAGE` / `VNC_DATA` — e.g. an exit notification on the graphics host.
- Whether `TERMINAL_RESIZE` is honoured by the runner or only by the browser-side emulator.
- The close code for a ticket that expired between mint and connect (we saw 1008 for a malformed ticket; expiry presumably gives the same).

## See also

- [02-run-flow.md](02-run-flow.md) — the surrounding sequence
- [05-subrunner.md](05-subrunner.md) — what runs inside the pty
- [06-mintticket.md](06-mintticket.md) — the ticket in the query string
- [08-graphics.md](08-graphics.md) — the `VNC_DATA` channel
- [09-graphics-stack.md](09-graphics-stack.md) — the X/VNC stack behind the graphics host
- [16-runner-protocol.md](16-runner-protocol.md) — the original live intercept
