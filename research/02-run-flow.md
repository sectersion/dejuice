# Run flow

One-line: the exact four-step sequence that turns "user pressed Run" into "a container executes our file", with the request shapes, the WS handshake, and the failure modes.

Why it matters: this is the shortest path to executing code in a JuiceMind sandbox from a script. It is what `lib/juice.js` implements (`mintTicket` → `runnerUrl` → `runCode`) and what `lib/cli.js run` drives. Everything else in `research/` is detail hanging off this sequence.

All examples use our own account only.

## The sequence

```
1  POST https://ide.juicemind.com/trpc/codeRun.mintTicket?batch=1   → ticket
2  WS   wss://code-runner.juicemind.com/?language=…&filename=…&projectId=…&ticket=…
3  WS   frames: client sends TERMINAL_RESIZE, server streams TERMINAL_MESSAGE
4  POST https://play.juicemind.com/api/users/trpc/app.sync   → telemetry
```

Steps 1–3 are the actual execution; step 4 is bookkeeping and can be skipped without affecting the run.

### Step 1 — mint a ticket

**verified** (live 2026-12-07):

```http
POST https://ide.juicemind.com/trpc/codeRun.mintTicket?batch=1
Authorization: Bearer <JWT>
Content-Type: application/json

{"0":{"ideId":"<ideId>"}}
```

```json
[{"result":{"data":{"ticket":"<JWT>"}}}]
```

The ticket is a JWT whose payload has exactly three claims — `p`, `d`, `exp` — and `exp` is ~60 s in the future. Full detail in [06-mintticket.md](06-mintticket.md).

### Step 2 — open the terminal socket

**verified**: the query parameters are

| Param | Value | Notes |
|---|---|---|
| `language` | `python`, `shell_runner`, `pythonturtle`, `java`, `nodejs`, … | see the enum in [05-subrunner.md](05-subrunner.md) |
| `filename` | `main.py` | the entry file inside the project |
| `projectId` | a non-UUID "mangled" token | **ignored by the server** — see gotchas |
| `maximizeWindows` | `true` | present in every capture |
| `ticket` | `<JWT>` from step 1 | the only credential the socket checks |

The graphics host takes one extra parameter, `enableGraphics=true`, and is a different hostname:

```
wss://code-runner-graphics.juicemind.com/?language=…&filename=…&projectId=…&maximizeWindows=true&enableGraphics=true&ticket=…
```

The handshake response is `101 Switching Protocols` with `sec-websocket-protocol: binary` echoed when the client offers it. `permessage-deflate` is **not** negotiated (verified with a raw TLS handshake: the server sends no `sec-websocket-extensions` header). See [03-ws-protocol.md](03-ws-protocol.md).

### Step 3 — frames

**verified**:

```
client → server  {"type":"TERMINAL_RESIZE","action":"resize","cols":80,"rows":24}
server → client  {"type":"TERMINAL_MESSAGE","message":"…"}
```

With `language=python` and `filename=main.py`, the runner fetches the file from the filestore and executes it automatically on connect — no start frame is needed. Output arrives as `TERMINAL_MESSAGE` chunks; there is no exit frame and the socket stays open after the program ends (verified: after `main.py` finished, the socket delivered nothing more and had to be closed by the client).

With `language=shell_runner` the socket is a bare shell in `~/JuiceMind/project`:

```
~/JuiceMind/project$
```

### Step 4 — telemetry

**verified** (live): `app.sync` rejects an event that lacks `eventId`, `sessionId` or `occurredAt` with a zod `400`; with all three it returns `{"result":{"data":{"recorded":1,"dropped":0}}}`.

```json
{"events":[{"eventId":"e1","sessionId":"s1","occurredAt":"2026-12-08T00:41:00.000Z","type":"code_run","data":{"projectId":"<ideId>","kind":"run"}}]}
```

`projectId` here is the plain `ideId`, not the mangled token.

## Timeline

**verified** — measured on a live run:

| Event | Time |
|---|---|
| `mintTicket` response | ~0.4 s |
| WS `101` upgrade | immediately after connect |
| first `TERMINAL_MESSAGE` | ~1–3 s after connect (container boot: bwrap + language runtime) |
| program output | follows |
| ticket expiry | ~60 s after mint |

## Evidence

**verified** — re-run end to end with the repo's own helpers:

```
node lib/cli.js run --ideId <ideId> --mangled <mangledProjectId> --lang python --file main.py --timeout 15000
```

Output is `ticket: <first 60 chars>…`, `ws: <first 120 chars>…`, then the captured terminal output.

**verified** — the individual steps, each run directly on 2026-12-07:

- `mintTicket` → `200`, ticket length 196 chars, payload keys `p,d,exp`, `exp` 59 s ahead of the current clock.
- WS with `language=python` → 11 `TERMINAL_MESSAGE` frames, the concatenated output being the program stdout.
- WS with `language=shell_runner` → prompt frame `\u001b[1;34m~/JuiceMind/project\u001b[0m$ `.
- WS with `language=cobol` → single frame `{"type":"TERMINAL_MESSAGE","message":"Unsupported language\r\r\n"}` then close.
- WS with `ticket=not-a-ticket` → close code **1008**, no frames.

**inferred** — that step 4 (`app.sync`) is what the web app uses for analytics/history rather than for control: the run completes without it, and the response body (`recorded`, `dropped`) is a counters payload, not a result. It may be required for the run to appear in the UI history panel — untested.

## Gotchas

- **The ticket is not single-use.** The docs in earlier notes said "single use"; **verified** wrong on 2026-12-07: the same ticket opened two sockets in a row, both of which worked. What *is* enforced is expiry (~60 s) and that the ticket's project must match the caller.
- **The `projectId` query parameter is ignored.** **verified**: connecting with `projectId=TOTALLY-BOGUS-ID` still produced a container bound to our own project, with `runconf.json` carrying the server's own project id. The ticket is the only thing that selects the project. `lib/juice.js` still exposes `mangledProjectId` because the browser sends it and it costs nothing to send.
- **No exit frame.** Do not wait for one; close the socket on a timeout. `lib/juice.js runCode` resolves with whatever output arrived when the timer fires.
- **The container boots per connection.** Two sockets = two containers, two `/unixdir/<runHash>` dirs, independent filesystems. Anything that must persist has to be created and used inside one run — this is why `tools/gshell.js` writes its script to `/tmp/probe.sh` and runs it in one go.
- **`app.sync` is not optional-shaped.** The obvious body `{"events":[{"type":"code_run","data":{...}}]}` is a `400`.
- **The PTY echoes your keystrokes**, and newlines arrive as `\r\r\n` — see [03-ws-protocol.md](03-ws-protocol.md).

## Reproduce (minimal, no repo helpers)

```js
const WebSocket = require('ws');
const ideId = '<ideId>', token = '<JWT>';

const r = await fetch('https://ide.juicemind.com/trpc/codeRun.mintTicket?batch=1', {
  method: 'POST',
  headers: { 'content-type': 'application/json', Authorization: 'Bearer ' + token },
  body: JSON.stringify({ 0: { ideId } }),
});
const ticket = (await r.json())[0].result.data.ticket;

const q = new URLSearchParams({
  language: 'python', filename: 'main.py',
  projectId: ideId, maximizeWindows: 'true', ticket,
});
const ws = new WebSocket('wss://code-runner.juicemind.com/?' + q, { maxPayload: 1 << 24 });
ws.on('open', () => ws.send(JSON.stringify({ type: 'TERMINAL_RESIZE', action: 'resize', cols: 80, rows: 24 })));
ws.on('message', (d) => {
  const j = JSON.parse(String(d));
  if (j.type === 'TERMINAL_MESSAGE') process.stdout.write(j.message);
});
setTimeout(() => ws.close(), 15000);
```

## Open questions

- Whether `app.sync` is required for the run to show up in the app's history.
- Whether the ~60 s ticket TTL is fixed or sliding (a second mint does not extend the first — untested).
- Whether there is an HTTP (non-WS) run endpoint, e.g. a `batchMode` submission route. The `batchMode` field in `runconf.json` implies the backend can drive a run headlessly, but no such route was ever observed — see [05-subrunner.md](05-subrunner.md).
- Whether `codeRun.mintTicket` accepts extra options (a language hint, a batch flag) that change the run.

## See also

- [03-ws-protocol.md](03-ws-protocol.md) — frame-level detail
- [05-subrunner.md](05-subrunner.md) — what runs inside the container
- [06-mintticket.md](06-mintticket.md) — the ticket
- [08-graphics.md](08-graphics.md) — the graphics variant of the socket
- [16-runner-protocol.md](16-runner-protocol.md) — the live intercept this was expanded from
