# API surface map

One-line: every JuiceMind HTTP/WS endpoint we have exercised, with the exact method, path, query and body shape — the map you consult before writing any automation.

Why it matters: the IDE backend is a tRPC server spread over four hosts plus a Cloud Run sandbox service. Nothing is documented by the vendor, and the frontend tRPC client (chunk `0wq28...`) is the only reference. Without this map, every new tool is a guess; with it, `lib/juice.js` is a thin wrapper over known routes.

Scope: our own account only. No endpoint below was tested against another user's project. All identifiers in the examples are placeholders: `<ideId>` is the sandbox/project uuid, `<JWT>` a Firebase idToken, `<ticket>` a `codeRun.mintTicket` value.

## tRPC conventions (observed on every host)

Verified 2026-12-07 against `ide.juicemind.com`.

| Convention | Shape |
|---|---|
| Path | `/trpc/<routeName>` (route names are dot-namespaced: `fileOperations.fetchFileSystem`) |
| Batch query | `?batch=1` — always present in our captures, including single-route calls |
| GET input | `?input=<urlencoded JSON object keyed by "0","1",...>` — one key per route in the batch |
| POST input | JSON body `{"0": <input>, "1": <input>}` — same keying |
| Response | JSON array, one element per route, in request order |
| Success element | `{"result":{"data": <data>}}` |
| Error element | `{"error":{"message": <string|zod issues>,"code": <int>,"data":{"code","httpStatus","path"}}}` |
| Auth | `Authorization: Bearer <Firebase idToken>` on every private route |
| Response `content-type` | `application/json` |
| Response headers seen | `vary: trpc-accept, accept, Origin`, `via: 1.1 google`, `x-cloud-trace-context`, `traceparent` |

Input keying is not optional: `POST /trpc/session.createCookie,session.createCookie?batch=1` with a body of `{"0":{...}}` returned **207 Multi-Status** — result for index 0, error for index 1 because input `1` was missing. Batch calls must carry an input for every route in the path.

## Host map

| Host | Protocol | Role |
|---|---|---|
| `play.juicemind.com` | HTTPS | Main app (Next.js App Router). `/api/users/trpc/*`, `/api/auth/trpc/*` |
| `classes.juicemind.com` | HTTPS | Same app, alternate domain. `/trpc/list`, `/trpc/notifications.list` |
| `ide.juicemind.com` | HTTPS + WSS | IDE backend. `/trpc/*`, `/upload/file`, `/file`, `/realtime` |
| `admin-api.juicemind.com` | HTTPS | `/trpc/siteSettings.get`, `/trpc/sessionWatchlist.checkWatchlist` |
| `juicemind-sandbox-prod-<id>.us-central1.run.app` | HTTPS | Cloud Run sandbox executor, `/trpc/list` |
| `code-runner.juicemind.com` | WSS | Code execution terminal (no graphics) |
| `code-runner-graphics.juicemind.com` | WSS | Code execution terminal + VNC channel |
| `identitytoolkit.googleapis.com` / `securetoken.googleapis.com` | HTTPS | Firebase auth (project `juicemind-a9d9e`) |
| `admin-api`, `va.tawk.to`, `embed.tawk.to`, `firebaseinstallations`, `firebaseremoteconfig` | HTTPS | Third-party / telemetry |

The Cloud Run host number changes with redeploys (`juicemind-sandbox-prod-1043717487308.us-central1.run.app` was the live one on 2026-12-07); resolve it from the browser network log rather than hard-coding it.

## ide.juicemind.com — tRPC routes

All verified live 2026-12-07 unless marked otherwise.

| Method | Route | Input | Returns |
|---|---|---|---|
| GET | `get` | `{projectId}` | `{exists, id, data:{type, chosenProjectLanguageByUser, entryPointFilePath, websiteId, userId, itemType, name, hasInitialized, createdAt}}` |
| POST | `updateWebsiteId` | `{projectId, websiteId}` | `{success:true}` |
| GET | `fileOperations.fetchFileSystem` | `{ideId}` | `{success, fileSystem:[{type,name,isSynced,version,updatedAt}]}` |
| GET | `fileOperations.getFile` | `{ideId, filepath}` | `{ideId, filepath, format, content, contentType, version}` |
| POST | `fileOperations.addFile` | `{ideId, filename, path, content?}` | `{success, fileSystem}` |
| POST | `fileOperations.removeFile` | `{ideId, filepath}` | `{success, fileSystem}` |
| POST | `fileOperations.addDir` | `{ideId, dirpath}` | `{success, fileSystem}` |
| POST | `fileOperations.removeDir` | `{ideId, dirpath}` | `{success, fileSystem}` |
| POST | `fileOperations.move` | `{ideId, fromPath, toPath}` | `{success, fileSystem}` |
| GET | `collab.getState` | `{id: "<ideId>_<filepath>"}` | `{teamsFilesItem:{editorState:{doc,comments,selection}, version}}` |
| POST | `collab.ensureState` | `{ideId, filepath, version}` | `{teamsFilesItem}` |
| POST | `collab.applyTransforms` | `{ideId, version, operationalTransformsJson, filepath}` | `{success:true}` |
| GET | `filestoreSync.checkForNewerEditsInFilestore` | `{ideId, filepath}` | `{newerEditsInFilestore: bool}` |
| POST | `codeRun.mintTicket` | `{ideId}` | `{ticket}` |

Note `get` takes `projectId` while the file routes take `ideId`; `updateWebsiteId` takes `projectId` too (verified: posting `ideId` returns a zod `invalid_type` for `projectId`).

### ide.juicemind.com — non-tRPC routes

| Method | Path | Query | Body | Returns |
|---|---|---|---|---|
| POST | `/upload/file` | `ideId`, `path`, `filename` | raw bytes, `Content-Type: application/octet-stream` | `{success:true, fileSystem:[...]}` |
| GET | `/file` | `ideId`, `path` (project-relative, e.g. `main.py`) | – | raw bytes, `Content-Type: application/octet-stream` |
| WSS | `/realtime` | – | – | upgrade 101; message format still unknown |

`/file` and `/upload/file` are not under `/trpc` and are not batch-encoded. `path` is the *relative* path: `path=%2F` returns `{"error":"Failed to read file","upstreamStatus":400}` while `path=main.py` returns the file. `/upload/file` accepts `path=/` (that is the only form we tried that worked).

## play.juicemind.com — tRPC routes

| Method | Route | Input | Returns |
|---|---|---|---|
| GET | `/api/users/trpc/getMe,settings.get` | `{}` | `[{id, createdAt, name, email, authProvider, isTeacher, isConsumer, lastSeen, referra…}, {settings…}]` |
| GET | `/api/users/trpc/settings.get` | `{}` | `{leftPanelSize, rightPanelSize, classItemRightPanel, editor:{ideTheme,ideFontSize,ideIndentSize,disableIdeWordWrap,vncAutoResize}, myClasses…}` |
| POST | `/api/users/trpc/app.sync` | `{events:[{eventId, sessionId, occurredAt, type, data}]}` | `{recorded, dropped}` |
| POST | `/api/auth/trpc/session.createCookie` | `{idToken}` | `{success:true, userId}` + `Set-Cookie: __session` (HttpOnly) |
| POST | `/api/auth/trpc/registerOrLoginUser` | `{authMethod:"email"\|"google", idToken, email, …}` | 400 unless `authMethod` **and** `email` are supplied — full input shape still unknown |

`app.sync` validates each event with zod and returns a `400` listing every missing field, e.g. `events.0.eventId`, `events.0.sessionId`, `events.0.occurredAt`. `occurredAt` is an ISO-8601 string. A run event looks like:

```json
{"events":[{"eventId":"e1","sessionId":"s1","occurredAt":"2026-12-08T00:41:00.000Z","type":"code_run","data":{"projectId":"<ideId>","kind":"run"}}]}
```

## Other hosts

| Host | Method + route | Input | Returns (verified) |
|---|---|---|---|
| `classes.juicemind.com` | GET `/trpc/list` | `{"0":{}}` | `{classes:[{id,name,archived,isReplit,role,createdAt,sortOrder}], sort}` |
| `classes.juicemind.com` | GET `/trpc/notifications.list` | `{"0":{limit:<n>,…}}` | 400 unless `limit` is given |
| `admin-api.juicemind.com` | GET `/trpc/siteSettings.get` | `{"0":{}}` | `{enableStudentSupportChat, maintenance:{active,message,severity}}` |
| `admin-api.juicemind.com` | GET `/trpc/sessionWatchlist.checkWatchlist` | `{"0":{}}` | `{watchedTeamId}` |
| `<sandbox>.run.app` | GET `/trpc/list` | `{"0":{"limit":30,"cursor":null}}` | `{items:[{id, data:{userId,itemType,type,chosenProjectLanguageByUser,name,…}}]}` |

## Evidence

**verified** — every row in the tables above was exercised on 2026-12-07 from `C:/Users/Oliver/dejuice` with `node -e` scripts using `lib/juice.js` (`trpcGet`, `trpcPost`) and plain `fetch`; e.g.

```
GET  https://ide.juicemind.com/trpc/fileOperations.fetchFileSystem?batch=1&input=%7B%220%22%3A%7B%22ideId%22%3A%22<ideId%22%7D%7D
POST https://ide.juicemind.com/trpc/codeRun.mintTicket?batch=1        body {"0":{"ideId":"<ideId>"}}
GET  https://ide.juicemind.com/file?ideId=<ideId>&path=main.py
POST https://ide.juicemind.com/upload/file?ideId=<ideId>&path=%2F&filename=<name>
```

**verified** — auth requirements: `codeRun.mintTicket` without `Authorization` returns `403` `{"error":{"message":"Not authorized to access this user project","code":-32003,…}}`; `fileOperations.addFile` with `path:"/"` returns `400` `"File paths must stay inside the IDE project"`.

**verified** — `wss://ide.juicemind.com/realtime` upgrades to `101 Switching Protocols` (raw TLS handshake; `wss://ide.juicemind.com/socket`, `/ws`, `/trpc/realtime` all return `404`).

**inferred** — the frontend route inventory in `research/17-frontend-ide.md` (chunks `0wq28…`, `0ptgx4n…`) is the source of the *frontend's* view of the API; it is a superset guess and we have not confirmed every route in it, so this document only lists routes we actually called.

## Reproduce

```js
// from the repo root, token in env
const juice = require('./lib/juice');
process.env.JUICEMIND_TOKEN = '<JWT>';
const ideId = '<ideId>';
(async () => {
  console.log(await juice.fetchFileSystem(ideId));            // list
  console.log((await juice.getFile(ideId, 'main.py')).content); // read
  console.log((await juice.mintTicket(ideId)).slice(0, 20));   // ticket
})();
```

`lib/juice.js` exposes `trpcGet(routes, inputs)`, `trpcPost(route, input)`, `getFile`, `getCollabState`, `fetchFileSystem`, `mintTicket`, `runnerUrl`, `runCode`, `runFile`. `lib/files.js` layers the file ops on top. `lib/cli.js` wraps the common cases:

```
node lib/cli.js run --ideId <ideId> --mangled <mangledProjectId>
node lib/cli.js getFile --ideId <ideId> --file main.py
```

## Gotchas

- **`ideId` vs `projectId`.** `get` and `updateWebsiteId` want `projectId`; the file and collab routes want `ideId`. Passing the wrong one produces a zod `invalid_type` error, not a 404.
- **Batch inputs must be dense.** `{"0":{...}}` for a two-route path returns `207` with a per-index error for the missing index.
- **Route errors are 500 for missing files.** `fileOperations.getFile` on a nonexistent path returns `500 INTERNAL_SERVER_ERROR "Failed to read IDE file nope.txt"`, not `404`.
- **The download route is `/file`, not `/trpc/file`.** `/trpc/file` returns a tRPC `NOT_FOUND` ("No procedure found on path").
- **`path` in `/file` is relative.** `path=%2F` and `path=/main.py` both fail with `upstreamStatus:400`; `path=main.py` works. The `filename` parameter on `/file` is optional and ignored.
- **Route names are namespaced by service.** `fileOperations.*`, `collab.*`, `filestoreSync.*`, `codeRun.*` are all on the same `ide.juicemind.com/trpc` prefix.
- **Tokens expire in ~1 h.** The Firebase idToken has `exp` ≈ `iat` + 3600; refresh via `securetoken.googleapis.com` (see [14-auth-flow.md](14-auth-flow.md)).

## Open questions

- `registerOrLoginUser` full input schema (we only know `authMethod`, `idToken`, `email` are required; the rest is unknown).
- `notifications.list` response shape and pagination cursor.
- Whether the Cloud Run sandbox host exposes routes beyond `list` (a `create` route was seen in an early capture but never called).
- The `/realtime` WS message format — connection upgrades, no traffic observed.
- Whether `classes.juicemind.com` serves the same route set as `play.juicemind.com` or only the class-related subset.

## See also

- [01-initial-capture.md](01-initial-capture.md) — how the surface was first observed
- [02-run-flow.md](02-run-flow.md) — the run sequence across these endpoints
- [06-mintticket.md](06-mintticket.md) — `codeRun.mintTicket` in detail
- [07-filesystem.md](07-filesystem.md) / [12-fileio.md](12-fileio.md) — file routes
- [12-fileio.md](12-fileio.md) — upload/download and programmatic writes
- [13-full-system-map.md](13-full-system-map.md) — hosts and flows overview
- [15-api-surface.md](15-api-surface.md) — the raw browser network log these rows came from
