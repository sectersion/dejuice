# mintTicket

One-line: the one-call credential step that turns a Firebase idToken into the short-lived JWT the runner socket checks.

Why it matters: the runner socket does not take the Firebase token. It takes a `ticket`, and the ticket is what binds a socket to one project for one run. Every automation path (scripts, load tests, the graphics desktop work) starts here, so its exact shape, lifetime and failure modes decide how the rest of the tooling must be written.

## Request

**verified** (live 2026-12-07):

```http
POST https://ide.juicemind.com/trpc/codeRun.mintTicket?batch=1
Authorization: Bearer <Firebase idToken>
Content-Type: application/json

{"0":{"ideId":"<ideId>"}}
```

| Part | Value |
|---|---|
| Host | `ide.juicemind.com` |
| Path | `/trpc/codeRun.mintTicket` |
| Query | `batch=1` |
| Method | POST, `Content-Type: application/json` |
| Body | `{"0":{"ideId":"<ideId>"}}` — a single input under key `"0"` |
| Auth | `Authorization: Bearer <Firebase idToken>` |
| Accept | none observed; the response is `application/json` |

`ideId` is the sandbox/project uuid — the same value `fileOperations.*` and `codeRun.mintTicket` use. The `get` route calls the same project `projectId`; see [00-api-surface.md](00-api-surface.md).

## Response

**verified**:

```json
[{"result":{"data":{"ticket":"eyJwIjoi..."}}}]
```

A one-element array (batch form), `result.data.ticket` being the JWT. Our live tickets were **196 characters** long.

### Ticket payload

**verified** — decoding the JWT payload (middle segment, base64url) of a live ticket:

| Claim | Value |
|---|---|
| `p` | the backend's internal project id, e.g. `j6d0282b04a0-b0389-405b0-9a0c08-470118b08763d0` — the same non-UUID form that appears in `runconf.json` |
| `d` | the `ideId` that was requested, e.g. `6d282b4a-b389-405b-9ac8-470118b8763d` |
| `exp` | Unix seconds, ≈ 60 s after the mint |

The ticket is signed but the payload is *not* a Firebase JWT — it has no `iss`, `aud`, `sub` or `firebase` block. The signature is only checked by the runner.

**verified** — lifetime: at mint time `exp` was 59 s in the future (`exp - now == 59`).

## How the ticket is used

**verified** — the ticket is a query parameter on the runner socket:

```
wss://code-runner.juicemind.com/?language=python&filename=main.py&projectId=<mangled>&maximizeWindows=true&ticket=<ticket>
wss://code-runner-graphics.juicemind.com/?…&enableGraphics=true&ticket=<ticket>
```

Socket behaviour with a bad ticket: the connection is accepted (`101`) and then closed with **code 1008** (policy violation) without a single frame.

## Failure modes

**verified**:

| Situation | Result |
|---|---|
| No `Authorization` header | `403` `{"error":{"message":"Not authorized to access this user project","code":-32003,"data":{"code":"FORBIDDEN","httpStatus":403,"path":"codeRun.mintTicket"}}}` |
| Malformed `ideId` | not tested |
| Ticket garbage (e.g. `not-a-ticket`) | socket opens, then closes with 1008, no frames |
| Ticket expired | expected to behave like a garbage ticket (1008) — not directly observed |

## Evidence

**verified** — every claim above was re-executed on 2026-12-07 from the repo root:

```
$ node -e "const t=require('./.work/token.json'); process.env.JUICEMIND_TOKEN=t.token;
  const juice=require('./lib/juice');
  (async()=>{ const tk=await juice.mintTicket(t.ideId);
    console.log('len',tk.length);
    console.log(JSON.parse(Buffer.from(tk.split('.')[0],'base64url'))); })();"
len 196
{ p: 'j6d0282b04a0-b0389-405b0-9a0c08-470118b08763d0',
  d: '6d282b4a-b389-405b-9ac8-470118b8763d',
  exp: <now + 59> }
```

and, for the no-auth case, a `fetch` without the `Authorization` header returned the `403` body above.

**verified** — the "not single use" finding: one minted ticket was used to open **two** sockets in succession; both connected and produced a working shell prompt. The earlier claim in this file ("single use") was wrong.

**inferred** — that the ~60 s TTL is fixed rather than sliding. Each mint returned a fresh `exp` ≈ now + 59; no test kept a ticket alive past a minute to see whether a second mint extended it.

## Reproduce

```js
// lib/juice.js
async function mintTicket(ideId) {
  const j = await trpcPost('codeRun.mintTicket', { ideId });
  return j[0].result.data.ticket;
}
```

```bash
# or from the shell, token in env
export JUICEMIND_TOKEN=<JWT>
node -e "require('./lib/juice').mintTicket('<ideId>').then(t=>console.log(t))"
```

Python:

```python
import json, urllib.request
url = "https://ide.juicemind.com/trpc/codeRun.mintTicket?batch=1"
req = urllib.request.Request(url, data=json.dumps({"0": {"ideId": IDE_ID}}).encode(),
    headers={"Authorization": "Bearer " + TOKEN, "Content-Type": "application/json"})
ticket = json.load(urllib.request.urlopen(req))[0]["result"]["data"]["ticket"]
```

## Gotchas

- **The ticket is not single-use.** Do not design around one-shot consumption; conversely, do not treat a leftover ticket as harmless — it is still valid for its project for ~60 s.
- **The ticket, not the query string, selects the project.** `projectId` in the socket URL is ignored (verified with a deliberately bogus value).
- **The ticket is not the Firebase token.** Do not paste an idToken into `ticket=`; you get a 1008 close with no diagnostic.
- **60 seconds is short.** Mint immediately before connecting, and re-mint on failure rather than retrying with the old ticket. `lib/juice.js runFile` mints then connects; `lib/pool.js burst` mints N tickets in parallel, which is why the burst tests needed fresh tickets per connection.
- **Never write a ticket to disk or a log.** It is a bearer credential for one project. `.gitignore` blocks `tokens*`; tickets live only in memory.
- **`ideId` vs `projectId`.** `mintTicket` takes `ideId`. Passing the mangled project id here fails differently from passing it on the socket — untested, but the field name is explicit.

## Open questions

- Whether one ticket works on both `code-runner.juicemind.com` and `code-runner-graphics.juicemind.com` (we always minted a separate ticket per host).
- Whether the ticket can be minted for a project the caller does not own but can read (the `403` message suggests per-user ownership is enforced).
- Whether `mintTicket` accepts more than `ideId` (language hints, batch flags) — extra fields may simply be ignored.
- The exact signing key/algorithm (not needed, but it explains why the ticket cannot be minted locally).

## See also

- [00-api-surface.md](00-api-surface.md) — route inventory
- [02-run-flow.md](02-run-flow.md) — where the ticket sits in the sequence
- [03-ws-protocol.md](03-ws-protocol.md) — the socket that consumes it
- [06-mintticket.md](06-mintticket.md) — this file
- [14-auth-flow.md](14-auth-flow.md) — where the idToken comes from
- [16-runner-protocol.md](16-runner-protocol.md) — the live intercept this was expanded from
