# 15 — API surface

**What this is:** the complete, verified catalogue of HTTP endpoints JuiceMind exposes, with
exact request bodies, response shapes, and error envelopes.

**Why it matters:** this is the reference you check against when a script returns something
unexpected. Every row here was executed against our own account on 2026-12-08 and the response
body recorded.

**verified** = we ran it and saw the body. **inferred** = deduced, reasoning given.

---

## 1. Transport rules (verified)

### tRPC over HTTP, batched

Base: `https://<host>/trpc` (or `https://play.juicemind.com/api/<area>/trpc`).

| | Form |
|---|---|
| Single query | `GET  {base}/{procedure}?batch=1&input={"0":{…}}` |
| Batched query | `GET  {base}/{p1},{p2}?batch=1&input={"0":{…},"1":{…}}` |
| Single mutation | `POST {base}/{procedure}?batch=1` body `{"0":{…}}` |
| Batched mutation | `POST {base}/{p1},{p2}?batch=1` body `{"0":{…},"1":{…}}` |

* The `input` query param is a **JSON object keyed by string index**, URL-encoded. `{}` (empty
  object) is the correct value for procedures that take no input.
* Batch responses are **always arrays**, one entry per input, in request order.
* Every entry is either `{"result":{"data":…}}` or `{"error":{…}}`.

**Verified** against the live batched bootstrap call:

```
GET https://ide.juicemind.com/trpc/get,fileOperations.fetchFileSystem?batch=1&input={"0":{"projectId":"<ideId>"},"1":{"ideId":"<ideId>"}}
```

### One exception: `app.sync`

`POST https://play.juicemind.com/api/users/trpc/app.sync` — **no `?batch=1`**, and the body is
**not** wrapped in `{"0":…}`:

```json
{"events":[{"eventId":"<UUID>","type":"app_session","sessionId":"<UUID>","occurredAt":"2026-12-08T00:44:26.737Z","data":{"deviceType":"desktop","browser":"Chrome","browserVersion":158,"os":"Windows"}}]}
```

Response: `{"result":{"data":{"recorded":1,"dropped":0}}}` (**verified**, captured from the live
page). `eventId`, `sessionId` and `occurredAt` are all **required strings** — omitting them gives
a 400 naming each missing field (**verified**).

### Headers

| Header | Direction | Value | Status |
|---|---|---|---|
| `Authorization` | request | `Bearer <Firebase ID token>` | **verified** — required on every tRPC route |
| `content-type` | request | `application/json` on POST | **verified** |
| `x-requested-with` | request | `XMLHttpRequest` (browser only) | **verified** in browser capture |
| `origin` | request | `https://play.juicemind.com` | **verified** |
| `x-request-id` | response | UUID | **verified** |
| `x-cloud-trace-context` | response | `trace/span` | **verified** |
| `vary` | response | `trpc-accept, accept, Origin, Accept-Encoding` | **verified** |
| `access-control-allow-origin` | response | `https://play.juicemind.com` | **verified** |
| `server` | response | `Google Frontend` | **verified** |

---

## 2. `ide.juicemind.com/trpc` — the IDE backend (verified)

### Queries (GET)

| Procedure | Input | Response `data` |
|---|---|---|
| `get` | `{projectId}` | `{exists, id, data:{type, chosenProjectLanguageByUser, entryPointFilePath, websiteId, userId, itemType, name, hasInitialized}}` |
| `fileOperations.fetchFileSystem` | `{ideId}` | `{success, fileSystem:[{type,name,isSynced,version,updatedAt}]}` |
| `fileOperations.getFile` | `{ideId, filepath}` | `{ideId, filepath, format:"text", content, contentType, version}` |
| `collab.getState` | `{id:"<ideId>_<filepath>"}` | `{teamsFilesItem:{editorState:{doc,comments,selection},version} \| null}` |
| `filestoreSync.checkForNewerEditsInFilestore` | `{ideId, filepath}` | `{newerEditsInFilestore:boolean}` |

`fileOperations.getFile` also accepts **POST** with the same input (**verified**) — useful when
the path contains characters that need encoding.

### Mutations (POST)

| Procedure | Input | Response `data` |
|---|---|---|
| `codeRun.mintTicket` | `{ideId}` | `{ticket}` |
| `collab.ensureState` | `{ideId, filepath}` | `{teamsFilesItem:{editorState,version}}` |
| `collab.applyTransforms` | `{ideId, version, operationalTransformsJson, filepath}` | `{success:true}` |
| `filestoreSync.acceptFilestoreChanges` | `{ideId, filepath}` | `{success, message, metadata:{originalContentLength,newContentLength,versionIncrement,appliedVersion}}` |
| `fileOperations.addFile` | `{ideId, filename, path, content?}` | `{success, fileSystem}` |
| `fileOperations.removeFile` | `{ideId, filepath}` | `{success, fileSystem}` |
| `fileOperations.addDir` | `{ideId, dirpath}` | `{success, fileSystem}` |
| `fileOperations.removeDir` | `{ideId, dirpath}` | `{success, fileSystem}` |
| `fileOperations.move` | `{ideId, fromPath, toPath}` | `{success, fileSystem}` (**verified in the earlier session; see `research/22`**) |

Every `fileOperations.*` mutation returns the **whole refreshed `fileSystem` array** — you never
need a follow-up list call.

### Confirmed absent (verified 2026-12-08)

| Attempted | Result |
|---|---|
| `GET  list` | 404 `No procedure found on path "list"` |
| `GET  settings.get` | 404 |
| `GET  getMe` | 404 |
| `GET  classes.list` | 404 |
| `GET  notifications.list` | 404 |
| `POST codeRun.run` | 404 |

Those routes live on the other hosts (§4, §5). There is **no** `codeRun.run`, so the WS is the
only execution path.

---

## 3. `play.juicemind.com/api/...` — the app (verified)

Base prefix differs by area: `/api/users/trpc`, `/api/auth/trpc`.

| Method | Path | Body / input | Response `data` |
|---|---|---|---|
| GET | `/api/users/trpc/getMe,settings.get?batch=1&input=%7B%7D` | `{}` | array of two results |
| GET | `/api/users/trpc/settings.get?batch=1&input=%7B%7D` | `{}` | `{leftPanelSize,rightPanelSize,classItemRightPanel,editor:{ideTheme,ideFontSize,ideIndentSize,disableIdeWordWrap,vncAutoResize},myClasses, hints, explore}` |
| GET | `/api/users/trpc/getMe` | `{}` | `{id, createdAt:{_seconds,_nanoseconds}, name, email, authProvider, isTeacher, isConsumer, lastSeen, referralCode, enrolledProjects, leftPanelSize…}` |
| POST | `/api/auth/trpc/session.createCookie?batch=1` | `{"0":{"idToken}}` | `{success, userId}` |
| POST | `/api/auth/trpc/session.createCookie,session.createCookie?batch=1` | `{"0":{"idToken"},"1":{"idToken"}}` | two `{success,userId}` |
| POST | `/api/auth/trpc/registerOrLoginUser?batch=1` | `{authMethod:'email'\|'google', email, isSignup, …}` | unknown — see `research/14` |
| POST | `/api/users/trpc/app.sync` | `{"events":[…]}` (**not** batched) | `{recorded,dropped}` |

`getMe` returns personal data (name, email, referral code). Redact before committing anything
derived from it.

---

## 4. `admin-api.juicemind.com/trpc` (verified)

| Method | Path | Response `data` |
|---|---|---|
| GET | `/trpc/siteSettings.get?batch=1&input=%7B%7D` | `{enableStudentSupportChat, maintenance:{active,message,severity}}` |
| GET | `/trpc/sessionWatchlist.checkWatchlist?batch=1&input=%7B%7D` | `{watchedTeamId:null}` |

The browser issues `siteSettings.get` **twice** in the same batch (`siteSettings.get,siteSettings.get?batch=1`) —
harmless duplicate.

---

## 5. `classes.juicemind.com/trpc` and the sandbox listing service (verified)

| Host | Path | Response `data` |
|---|---|---|
| `classes.juicemind.com` | `GET /trpc/list?batch=1&input={"0":{}}` | `{classes:[{id,name,archived,isReplit,role,createdAt,sortOrder}], sort}` |
| `juicemind-sandbox-prod-<n>.us-central1.run.app` | `GET /trpc/list?batch=1&input={"0":{"limit":30,"cursor":null}}` | `{items:[{id, data:{userId,itemType,type,chosenProjectLanguageByUser,name,entryPointFilePath,hasInitialized,websiteId,createdAt}}]}` |

---

## 6. Non-tRPC endpoints

### File upload (verified)

```
POST https://ide.juicemind.com/upload/file?ideId=<ideId>&path=/&filename=<name>
Authorization: Bearer <ID token>
Content-Type: application/octet-stream

<raw bytes>
```

Response:

```json
{"success":true,"fileSystem":[{"isSynced":true,"name":"main.py","type":"file","version":1796690679102.5366,"updatedAt":1796690679102.5366},
                               {"isSynced":true,"name":"probe-upload.txt","type":"file","version":1796690694501.143,"updatedAt":1796690694501.143}]}
```

Note the **key order differs** from the tRPC variant (`isSynced,name,type,version,updatedAt` vs
`type,name,isSynced,version,updatedAt`) — cosmetic, but do not write brittle parsers.

**Inconsistency worth remembering:** `upload/file` accepts `path=/`, while
`fileOperations.addFile` **rejects** `path=/` with
`"File paths must stay inside the IDE project"` (**verified**, 400 `BAD_REQUEST`).

### App shell (verified)

`GET https://play.juicemind.com/sandbox/<ideId>` → 200 `text/html`, `<title>Sandbox - JuiceMind</title>`,
~21 KB of SSR HTML plus ~41 `<script src="/_next/static/chunks/…">` tags. Requires the
`Authorization` header to render the IDE rather than a login redirect.

---

## 7. Error envelopes (verified)

### Procedure not found — HTTP 404

```json
[{"error":{"message":"No procedure found on path \"codeRun.run\"","code":-32004,
           "data":{"code":"NOT_FOUND","httpStatus":404,"path":"codeRun.run"}}}]
```

### Input validation — HTTP 400

```json
[{"error":{"message":"[\n  {\n    \"code\": \"custom\",\n    \"path\": [\n      \"path\"\n    ],\n    \"message\": \"File paths must stay inside the IDE project\"\n  }\n]",
           "code":-32600,
           "data":{"code":"BAD_REQUEST","httpStatus":400,"path":"fileOperations.addFile"}}}]
```

The `message` is a **JSON string** containing a serialised Zod issue array: each issue has
`code`, `path` (array of strings/numbers), `message`, and optionally `expected`/`received`.

### Version conflict — HTTP 409

```json
[{"error":{"message":"Version mismatch pushing probe2.txt at version 1","code":-32009,
           "data":{"code":"CONFLICT","httpStatus":409,"path":"collab.applyTransforms"}}}]
```

### Error code summary

| HTTP | tRPC `code` | `data.code` |
|---|---|---|
| 400 | `-32600` | `BAD_REQUEST` |
| 404 | `-32004` | `NOT_FOUND` |
| 409 | `-32009` | `CONFLICT` |

---

## 8. Reproduce the route census

```bash
export JUICEMIND_TOKEN=<ID token>
export JUICEMIND_IDE_ID=<ideId>

probe() { # method, base, route, json-input
  local m=$1 base=$2 route=$3 body=$4
  if [ "$m" = GET ]; then
    curl -s -o /tmp/o -w "%{http_code} " -H "Authorization: Bearer $JUICEMIND_TOKEN" \
      "$base/$route?batch=1&input=$(printf '%s' "$body" | jq -sRr @uri)"
  else
    curl -s -o /tmp/o -w "%{http_code} " -X POST -H "Authorization: Bearer $JUICEMIND_TOKEN" \
      -H 'content-type: application/json' -d "{\"0\":$body}" "$base/$route?batch=1"
  fi
  echo "$route :: $(head -c 200 /tmp/o)"
}

probe GET  https://ide.juicemind.com/trpc fileOperations.fetchFileSystem "{\"ideId\":\"$JUICEMIND_IDE_ID\"}"
probe POST https://ide.juicemind.com/trpc codeRun.mintTicket "{\"ideId\":\"$JUICEMIND_IDE_ID\"}"
probe POST https://ide.juicemind.com/trpc codeRun.run '{}'      # → 404
```

`lib/juice.js` implements `trpcGet` / `trpcPost` and is the shortest way to run this from node;
`lib/files.js` wraps the file routes.

---

## 9. Gotchas

1. **`batch=1` changes the response shape.** Without it you get a bare object; with it you get
   an array. `lib/juice.js` always sends `batch=1` and always indexes `j[0].result.data`.
2. **Route names are namespaced by area.** `settings.get` 404s on `ide` but works on
   `play/api/users`. `list` 404s on `ide` but works on `classes` and on the run.app service.
3. **`app.sync` is the odd one out** — no `batch=1`, no `{"0":…}` wrapper.
4. **Validation errors bury the useful part inside a JSON string.** You have to
   `JSON.parse` the `message` again to read the Zod issues.
5. **Mutations return the whole `fileSystem`.** Treat that array as the new truth; a second
   `fetchFileSystem` right after a mutation is usually redundant (though harmless).
6. **`version` and `updatedAt` are floats** with millisecond precision
   (`1796690661611.177`). Compare them as numbers, never as strings.

---

## 10. Open questions

| Question | How to settle it |
|---|---|
| Exact `registerOrLoginUser` happy-path body | hook `fetch` during a fresh signup |
| Are there `fileOperations.*` procedures we never found (copy, rename-as)? | fuzz procedure names against the 404 message — it echoes the path |
| Does `collab.getState` accept a batch of several files? | try `collab.getState` with inputs `{"0":…,"1":…}` |
| Do `fileOperations.move` / `addDir` accept paths with a leading `/`? | try both and compare the 400s |
| Any procedure on `play` beyond `users`/`auth`? | enumerate `/api/*/trpc/*` from the RSC payload |

---

## 11. Cross-links

- `research/13-full-system-map.md` — the graph these routes sit in
- `research/14-auth-flow.md` — the `Authorization` header and `session.createCookie`
- `research/16-runner-protocol.md` — `codeRun.mintTicket` and the WS it feeds
- `research/22-fileio.md` — the `fileOperations.*` family in detail
- `research/23-fileio-write.md` — `collab.applyTransforms` in detail
