# Initial capture

One-line: what the first pass over the JuiceMind web app showed — hosts, bootstrap requests, browser storage layout — sanitised, with instructions for re-running the capture.

Why it matters: the endpoint map in [00-api-surface.md](00-api-surface.md) is a distilled version of this capture. If the API changes, this is the document you re-run to find out what moved. It is also the only place that records how a browser session is turned into a usable token, which is the first hurdle for any automation.

Sanitisation rules used throughout this file: no raw HAR is committed (`.gitignore` blocks `*.har`), no ticket, cookie or token value appears, and user identifiers are written as `<ideId>` / `<uid>` / `<JWT>`.

## What was captured

Session: Chrome, logged in as our own account, on `https://play.juicemind.com/sandbox/<ideId>` with the devtools Network panel recording and "Preserve log" on. Sanitised summary of the request classes seen:

| Class | Host | Observed requests |
|---|---|---|
| App shell | `play.juicemind.com` | `GET /sandbox/<ideId>?_rsc=…` (Next.js RSC payload), chunk JS, `GET /api/users/trpc/getMe,settings.get?batch=1` |
| Session | `play.juicemind.com` | `POST /api/auth/trpc/session.createCookie,session.createCookie?batch=1`, `POST /api/auth/trpc/registerOrLoginUser?batch=1` |
| Admin | `admin-api.juicemind.com` | `GET /trpc/siteSettings.get?batch=1&input={}`, `GET /trpc/sessionWatchlist.checkWatchlist?batch=1&input={}` |
| Classes | `classes.juicemind.com` | `GET /trpc/list?batch=1&input={"0":{}}`, `GET /trpc/notifications.list?batch=1&input={}` |
| Sandboxes | `<sandbox>.run.app` | `GET /trpc/list?batch=1&input={"0":{"limit":30,"cursor":null}}` |
| IDE | `ide.juicemind.com` | `GET /trpc/get,fileOperations.fetchFileSystem?batch=1&input=…`, `POST /trpc/collab.ensureState?batch=1`, `GET /trpc/filestoreSync.checkForNewerEditsInFilestore?batch=1&input=…` |
| Run | `ide.juicemind.com` + `code-runner.juicemind.com` | `POST /trpc/codeRun.mintTicket?batch=1`, then the `wss://code-runner.juicemind.com/?…` socket |
| Telemetry | `play.juicemind.com` | `POST /api/users/trpc/app.sync` with a `code_run` event |
| Third party | `va.tawk.to`, `embed.tawk.to` | chat widget settings + session start |
| Firebase | `identitytoolkit.googleapis.com`, `securetoken.googleapis.com`, `firebaseinstallations`, `firebaseremoteconfig` | sign-in, refresh, install id, remote config fetch |

## Bootstrap order

**verified** (from the browser capture, cross-checked against live calls) — the app boots in this order:

1. `siteSettings.get` + `sessionWatchlist.checkWatchlist` (admin API, no IDE dependency)
2. `getMe` + `settings.get` (play app, establishes the user)
3. `get` (project record) + `fileOperations.fetchFileSystem` (file list) — the IDE pair
4. `collab.ensureState` for each open file, then `filestoreSync.checkForNewerEditsInFilestore` per file to decide whether to pull the filestore copy
5. On Run: `codeRun.mintTicket` → WS connect → `app.sync`

The IDE pair is a single batched call: `GET /trpc/get,fileOperations.fetchFileSystem?batch=1&input={"0":{"projectId":…},"1":{"ideId":…}}`, and tRPC answers with one array element per route in request order.

## Response shapes seen in the capture

```jsonc
// GET /trpc/get  (route 0)
{"result":{"data":{"exists":true,"id":"<ideId>","data":{
  "type":"pythonvm","chosenProjectLanguageByUser":"pythonvm",
  "entryPointFilePath":null,"websiteId":"<websiteId>","userId":"<uid>",
  "itemType":"sandbox","name":"<name>","hasInitialized":true}}}}

// GET /trpc/fileOperations.fetchFileSystem  (route 1)
{"result":{"data":{"success":true,"fileSystem":[
  {"name":"main.py","isSynced":true},{"name":"canary-local.txt","isSynced":true}]}}}
```

The `fileSystem` entries in the browser capture were truncated in the log view; calling the route directly shows the full entry: `{"type":"file","name":…,"isSynced":…,"version":<float ms>,"updatedAt":<float ms>}`.

## Browser storage layout

**verified** in the browser session that produced this capture:

| Store | Key | Value |
|---|---|---|
| IndexedDB | database **`firebaseLocalStorageDb`**, object store `firebaseLocalStorage` | `{refreshToken}` (the Firebase refresh token) |
| localStorage | `twk_*`, `anonymousUserId`, `supportChatDisabledForStudents` | tawk.to widget state, anonymous id, feature flag |
| cookies | `__session` (HttpOnly), `_ga`, `TawkConnectionTime`, `twk_uuid_*` | app session + analytics/chat |
| memory | – | the Firebase `idToken` (JS SDK keeps it in memory, not storage) |

**Gotcha — the IndexedDB database is named `firebaseLocalStorageDb`, not `firebaseLocalStorage`.** `firebaseLocalStorage` is the *object store* inside it. Searching for a database by the store name finds nothing and looks like "the token is not persisted". Open the database named `firebaseLocalStorageDb` and read the `firebaseLocalStorage` object store.

**Gotcha — extract the refresh token without truncating it.** The value is a ~900–1000 character JWT. Copying it through a console that truncates strings (or `String.slice(0,100)`) yields a token that passes a "looks like a JWT" eyeball check but fails at `securetoken.googleapis.com`. Verify by length and by decoding the payload before use:

```
node -e "const t=require('./.work/token.json').token; console.log(t.length, JSON.parse(Buffer.from(t.split('.')[1],'base64url')).exp)"
```

Our working extraction is stored in `.work/token.json` (`{token, ideId, uid}`), produced by `.work/token_extract.json` (`{token, len, email, uid}`). `.work/` is scratch and never committed; `.gitignore` also blocks `tokens*` and `cookies.txt`.

## Evidence

**verified** — the table in "What was captured" comes from the devtools Network panel of our own Chrome session on `play.juicemind.com`, with "Preserve log" enabled, on 2026-12-06/07. The raw HAR was never committed (`.gitignore` blocks `*.har`); everything quoted here was re-read from the devtools MCP request list.

**verified** — the bootstrap order and the response shapes were cross-checked by calling the same routes directly with `lib/juice.js` (`trpcGet`/`trpcPost`): `getMe`, `get`, `fileOperations.fetchFileSystem`, `codeRun.mintTicket` and `app.sync` all answered as shown. The `get` payload above is the real response body of `GET /trpc/get`.

**verified** — the IndexedDB layout was read out of the live page (`indexedDB.open('firebaseLocalStorageDb')` → object store `firebaseLocalStorage` → `firebase:authToken:…` key holding `{token, refreshToken, …}`), and the refresh token was then used successfully against `securetoken.googleapis.com` — which is how we know the store name is right rather than merely plausible.

**inferred** — that the `firebaseinstallations` / `firebaseremoteconfig` calls are standard Firebase SDK housekeeping rather than JuiceMind-specific logic; they were never inspected.

## Reproduce

Chrome DevTools MCP is available in this environment:

```
mcp__plugin_chrome-devtools-mcp_chrome-devtools__list_pages
mcp__plugin_chrome-devtools-mcp_chrome-devtools__navigate_page   {url: "https://play.juicemind.com/sandbox/<ideId>"}
mcp__plugin_chrome-devtools-mcp_chrome-devtools__list_network_requests {pageId: <id>, includePreservedRequests: true}
mcp__plugin_chrome-devtools-mcp_chrome-devtools__list_console_messages {pageId: <id>}
```

For the request/response bodies of a single call:

```
mcp__plugin_chrome-devtools-mcp_chrome-devtools__get_network_request {pageId: <id>, reqid: <id>}
```

To hook the Run button and capture mintTicket + the WS URL without a proxy, the in-page hook used on 2026-12-07 (see [16-runner-protocol.md](16-runner-protocol.md)) overrides `fetch`, `XMLHttpRequest` and `WebSocket` to record URLs and payloads into `window.__reqs`.

To pull the token out of IndexedDB in the page:

```js
// browser console — the database name is firebaseLocalStorageDb
const db = await new Promise((res) => {
  const r = indexedDB.open('firebaseLocalStorageDb');
  r.onsuccess = () => res(r.result);
});
const tx = db.transaction('firebaseLocalStorage', 'readonly');
const req = tx.objectStore('firebaseLocalStorage').get('firebase:authToken:...Android:...');
req.onsuccess = () => console.log(req.result); // {token, refreshToken, ...}
```

The exact key contains the Firebase SDK's provider suffix — enumerate the store rather than guessing the key.

## Gotchas

- **Do not commit the HAR.** `.gitignore` already blocks `*.har`; export to a temp dir and sanitise before quoting anything here.
- **RSC responses are not JSON.** `GET /sandbox/<ideId>?_rsc=…` returns a Next.js flight payload; parse it only to find the embedded tRPC calls, don't expect a JSON body.
- **Chunk names change on every deploy.** The `cm-*`, `0wq28*` chunk ids in [17-frontend-ide.md](17-frontend-ide.md) are build-specific; use them only to locate code, never as a stable selector.
- **Two hosts serve the same app.** `play.juicemind.com` and `classes.juicemind.com` are the same Next.js deployment under different hostnames; the route split between them is not documented and may change.
- **The refresh token outlives the idToken.** The idToken lives ~1 h in memory; the refresh token in IndexedDB is the durable credential. See [14-auth-flow.md](14-auth-flow.md).

## Open questions

- Whether the `firebaseLocalStorageDb` database has other object stores (only `firebaseLocalStorage` was checked).
- The exact payload of the `firebaseinstallations` / `firebaseremoteconfig` calls (not needed for automation, still unlogged).
- Whether `app.sync` events other than `code_run` exist and what their `type` values are.
- Whether a second `registerOrLoginUser` call creates a second user row or updates in place.

## See also

- [00-api-surface.md](00-api-surface.md) — the map distilled from this capture
- [02-run-flow.md](02-run-flow.md) — the run sequence
- [13-full-system-map.md](13-full-system-map.md) — hosts and end-to-end flows
- [14-auth-flow.md](14-auth-flow.md) — token lifecycle
- [15-api-surface.md](15-api-surface.md) — the raw sanitised network log
- [17-frontend-ide.md](17-frontend-ide.md) — frontend structure, chunks, CSS vars
