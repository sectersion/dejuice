# 22 — File I/O: listing, reading, creating, moving, deleting

**What this is.** The complete set of JuiceMind endpoints that list, read, create, rename,
move and delete the files of a project — the tRPC `fileOperations.*` family, the two
raw-byte routes, and the `collab.*` / `filestoreSync.*` routes that sit alongside them.

**Why it matters.** A JuiceMind project *is* a directory of files, and the runner executes
whatever is in it. This file is the structural half of the file layer: how to find out what
a project contains, how to read a file, and how to add, rename and remove entries. The
content-write half (how to change what is *inside* a file) is
[`23-fileio-write.md`](23-fileio-write.md), and it depends on the two-store model explained
in §2 — read that section before writing any code against these routes.

All observations were made against our own account on 2026-12-08, project
`6d282b4a-b389-405b-9ac8-470118b8763d`. **verified** = we ran it and saw the result.
**inferred** = deduced, reasoning given.

---

## 1. Where the routes live

| Host | Prefix | Used for |
|---|---|---|
| `ide.juicemind.com` | `/trpc/<procedure>` | everything structured |
| `ide.juicemind.com` | `/file`, `/upload/file` | raw bytes in and out (not tRPC) |
| `code-runner.juicemind.com` | – | the container; sees the same files at `/root/JuiceMind/project` |

All tRPC calls carry `Authorization: Bearer <Firebase ID token>` (see
[`14-auth-flow.md`](14-auth-flow.md)) and use the batched form documented in
[`15-api-surface.md`](15-api-surface.md): input is a JSON object keyed by string index,
responses are arrays of `{result:{data}}` / `{error:{…}}`.

---

## 2. The two-store model (verified)

A file's content exists in **two** places, and they can disagree:

| store | what it is | read by | written by |
|---|---|---|---|
| **collab doc** | a CodeMirror 6 document: `{editorState:{doc, comments, selection}, version}` | `collab.getState`, `collab.ensureState`, and **`fileOperations.getFile`** | `collab.applyTransforms` |
| **filestore** | the file as it exists on disk — what the container mounts | the container, via `filestoreSync.checkForNewerEditsInFilestore` | `/upload/file`, `fileOperations.addFile`, `fileOperations.removeFile`, and (asynchronously) `collab.applyTransforms` |

**`fileOperations.getFile` returns the collab doc, not the filestore.** This is the single
most important fact in this file and it is easy to get wrong.

**Verified** experiment (`.work/storemodel4.js`): upload a file containing `AAAA\n`, then
upload the **same filename** again with `ZZZZZZ\n`. The second upload changes only the
filestore. Observed:

| read | after the out-of-band upload |
|---|---|
| `collab.getState` | `"AAAA\n"` v1 — unchanged |
| `fileOperations.getFile` | `"AAAA\n"` v1 — **unchanged** |
| `filestoreSync.checkForNewerEditsInFilestore` | **`true`** — the filestore now has newer edits |

Only after `filestoreSync.acceptFilestoreChanges` (which pulls the filestore copy into the
doc) did `getFile` return `"ZZZZZZ\n"`. So `getFile` follows the **doc**.

**The flag is the divergence detector.** `checkForNewerEditsInFilestore` returns `true`
exactly when the filestore copy is newer than the doc — that is what it is for, and it is the
signal to call `acceptFilestoreChanges`. When everything is in sync it returns `false`
(verified: `false` after an upload, `false` after an `applyTransforms` write, `true` after a
duplicate `addFile` — see §5).

---

## 3. Route table (verified)

### 3.1 Reads

| Method | Route | Input | `data` |
|---|---|---|---|
| GET | `fileOperations.fetchFileSystem` | `{ideId}` | `{success, fileSystem:[…]}` |
| GET or POST | `fileOperations.getFile` | `{ideId, filepath}` | `{ideId, filepath, format, content, contentType, version}` |
| GET | `collab.getState` | `{id:"<ideId>_<filepath>"}` | `{teamsFilesItem:{editorState:{doc,comments,selection}, version} \| null}` |
| GET | `filestoreSync.checkForNewerEditsInFilestore` | `{ideId, filepath}` | `{newerEditsInFilestore: boolean}` |

### 3.2 Mutations

| Method | Route | Input | `data` |
|---|---|---|---|
| POST | `fileOperations.addFile` | `{ideId, filename, path, content?}` | `{success, fileSystem}` |
| POST | `fileOperations.removeFile` | `{ideId, filepath}` | `{success, fileSystem}` |
| POST | `fileOperations.addDir` | `{ideId, dirpath}` | `{success, fileSystem}` |
| POST | `fileOperations.removeDir` | `{ideId, dirpath}` | `{success, fileSystem}` |
| POST | `fileOperations.move` | `{ideId, fromPath, toPath}` | `{success, fileSystem}` |
| POST | `collab.ensureState` | `{ideId, filepath}` | `{teamsFilesItem:{editorState, version}}` |
| POST | `collab.applyTransforms` | `{ideId, version, operationalTransformsJson, filepath}` | `{success:true}` |
| POST | `filestoreSync.acceptFilestoreChanges` | `{ideId, filepath}` | `{success, message, metadata:{originalContentLength,newContentLength,versionIncrement,appliedVersion}}` |

**Every `fileOperations.*` mutation returns the whole refreshed `fileSystem` array**, so one
call both performs the operation and reports the new state; a follow-up
`fetchFileSystem` is usually redundant.

### 3.3 Raw bytes

| Method | Route | Query | Body / response |
|---|---|---|---|
| POST | `/upload/file` | `ideId`, `path`, `filename` | raw bytes in → `{success, fileSystem}` out |
| GET | `/file` | `ideId`, `path` | raw bytes out, `content-type: application/octet-stream` |

---

## 4. The file list

**Verified** (`GET fileOperations.fetchFileSystem`):

```json
{"result":{"data":{"success":true,"fileSystem":[
  {"type":"file","name":"main.py","isSynced":true,"version":1796694905290.5562,"updatedAt":1796694905290.5562},
  {"type":"folder","name":"zzdir-shape","fileSystem":[],"isSynced":true,"version":0}
]}}}
```

| field | files | folders |
|---|---|---|
| `type` | `"file"` | `"folder"` |
| `name` | base name | directory name |
| `isSynced` | true in every capture | true in every capture |
| `version` | float epoch **milliseconds** (`1796694905290.5562`) | **integer `0`** |
| `updatedAt` | same float as `version` | absent |
| `fileSystem` | absent | nested array — `[]` for an empty dir |

Two things worth knowing:

* **Two different `version` scales.** The float in the file list is a write timestamp; the
  integer in `getFile` / `collab.getState` is the document version. Comparing them is a bug.
* **The list is root-level only.** A file created inside a directory does **not** appear in
  the top-level list (verified: `addFile` with `path:"zzdir-probe"` returned `success:true`,
  but the subsequent list showed only `folder:zzdir-probe` and no entry for the new file).
  A folder entry appears, with an empty nested `fileSystem` array.

---

## 5. Creating files — and the truncation trap

### 5.1 `fileOperations.addFile`

**Verified** on a fresh name:

```
POST /trpc/fileOperations.addFile?batch=1
{"0":{"ideId":"<IDE_ID>","filename":"probe-x.txt","path":""}}
→ 200 {"result":{"data":{"success":true,"fileSystem":[…]}}}
```

| variant | result |
|---|---|
| `path:""` | 200, file created |
| `path:"/"` | **400** — Zod issue, `"File paths must stay inside the IDE project"`, path `["path"]` |
| `path:"/zzdir-probe"` | **400** — same message (leading slash rejected) |
| `path:"zzdir-probe"` | 200, file created **inside the directory** |
| `path:"zzdir-probe/"` | 200 (trailing slash accepted) |
| `content:"…"` supplied | accepted, **ignored** — the file is created empty |

A file created this way has **no collab document**: `collab.getState` for it returns
`teamsFilesItem: null` (verified). You must call `collab.ensureState` before you can write
to it — see [`23-fileio-write.md`](23-fileio-write.md).

### 5.2 `addFile` with a name that already exists **truncates the file**

**Verified** (`.work/dupadd2.js`, `.work/dupadd3.js`). This is the worst behaviour in the
whole file layer.

Sequence: create `probe-dup3.txt`, write `content-v1\n` into it through the collab doc, then
call `fileOperations.addFile` again **with the same filename**.

| read | before the duplicate `addFile` | after the duplicate `addFile` |
|---|---|---|
| `fileOperations.getFile` | `"content-v1\n"` v2 | `"content-v1\n"` v2 — **unchanged** |
| `collab.getState` | `"content-v1\n"` v2 | `"content-v1\n"` v2 — **unchanged** |
| `checkForNewerEditsInFilestore` | `false` | **`true`** |
| file size **in the container** | 11 bytes | **0 bytes** |

So the duplicate `addFile` created a **new, empty file in the filestore**, overwriting the
existing one on disk, while the doc (and therefore `getFile`) kept reporting the old text.
The API and the disk now disagree, and the container — which runs the file — sees an empty
file.

Calling `filestoreSync.acceptFilestoreChanges` afterwards **destroys the content**: the
response was `{"originalContentLength":11,"newContentLength":0,"versionIncrement":1,
"appliedVersion":3}` and the doc became `""`. This is the pull direction: it replaces the
doc with the filestore copy.

**Rule: never call `addFile` on a name that may already exist.** Delete first, or use
`/upload/file` and accept that it overwrites the filestore copy.

### 5.3 `/upload/file`

**Verified**:

```http
POST https://ide.juicemind.com/upload/file?ideId=<IDE_ID>&path=/&filename=zz-ct.txt
Authorization: Bearer <JWT>
Content-Type: application/octet-stream

x
```

→ `200`, `content-type: application/json`:

```json
{"success":true,"fileSystem":[{"isSynced":true,"name":"zz-ct.txt","type":"file","version":1796695955327.37,"updatedAt":1796695955327.37}]}
```

* The uploaded bytes land in the **filestore**.
* `path` accepts `/` (project root) or an existing directory (`path:"zzdir-probe"` →
  the file lands inside it — verified).
* **Uploading over an existing file replaces the filestore copy only** (§2) — the doc is
  left alone until you call `acceptFilestoreChanges`.
* The doc is **not** created by the upload itself: `collab.getState` right after an upload
  returned `teamsFilesItem: null` (verified, `.work/storemodel2.js`). Calling
  `collab.ensureState` materialises it **from the filestore**, so the doc then contains
  exactly the uploaded bytes (verified: `"AAAA\n"`).

---

## 6. Reading a file

**Verified** — `GET /trpc/fileOperations.getFile?batch=1&input={"0":{"ideId":"…","filepath":"main.py"}}`:

```json
{"result":{"data":{"ideId":"<IDE_ID>","filepath":"main.py","format":"text",
  "content":"…","contentType":"application/octet-stream","version":15}}}
```

| field | value |
|---|---|
| `format` | `"text"` in every capture |
| `content` | the **doc** content (§2), not the filestore copy |
| `version` | integer document version (`15` for `main.py` after our edits) |
| `contentType` | **derived from the file extension** — see the table below |

**`contentType` is extension-derived** (verified, `.work/ctype.js` — six files uploaded with
identical content):

| filename | `contentType` |
|---|---|
| `zz-ct.txt` | `text/plain; charset=utf-8` |
| `zz-ct.md` | `text/markdown; charset=utf-8` |
| `zz-ct.json` | `application/json; charset=utf-8` |
| `zz-ct.js` | `application/javascript; charset=utf-8` |
| `zz-ct.py` | `application/octet-stream` |
| `zz-ct` (no extension) | `application/octet-stream` |

> **Correction to earlier notes in this repo.** `research/07-filesystem.md` and
> `research/12-fileio.md` say `getFile` "always" returns `application/octet-stream` "even for
> text files". That is only true for extensions missing from the server's MIME table —
> notably **`.py`**, which is the language every sandbox uses. A client that branches on
> `contentType` will treat Python source as binary.

**A missing file is a 500, not a 404** (verified):

```json
{"error":{"message":"Failed to read IDE file nope.txt","code":-32603,
          "data":{"code":"INTERNAL_SERVER_ERROR","httpStatus":500,"path":"fileOperations.getFile"}}}
```

---

## 7. Folders, moves, deletes

**Verified** (`.work/routeprobe.js`):

| call | result |
|---|---|
| `addDir {ideId, dirpath:"zzdir-probe"}` | 200; the list gains `{"type":"folder","name":"zzdir-probe","fileSystem":[],"isSynced":true,"version":0}` |
| `move {ideId, fromPath:"main.py", toPath:"zzdir-probe/main.py"}` | 200; `main.py` **disappears from the root list** — so `move` supports cross-directory moves, not just renames |
| `move {ideId, fromPath:"zzdir-probe/main.py", toPath:"main.py"}` | 200; `main.py` reappears at the root |
| `removeDir {ideId, dirpath:"zzdir-probe"}` | 200; the folder entry is gone |
| `removeFile {ideId, filepath:"zztmp.txt"}` | 200; the entry is gone from the list |

**Deleting a file does not delete its collab document** (verified): after `removeFile`, the
collab doc for that path was still there (v1, content `""`) and `getFile` still answered
**200** with the old content. A deleted file therefore still has a readable document — the
list and the read route disagree after a delete.

---

## 8. Raw byte routes

**Verified**:

```bash
# download
curl -s -H "Authorization: Bearer $JUICEMIND_TOKEN" \
  "https://ide.juicemind.com/file?ideId=$JUICEMIND_IDE_ID&path=main.py" -o main.py
```

| `path` value | result |
|---|---|
| `main.py` | 200, raw bytes |
| `zzdir-probe/sub.txt` | 200, raw bytes (**nested paths work** — verified) |
| `%2F` | 400 `{"error":"Failed to read file","upstreamStatus":400}` |
| `/main.py` | 400 same |
| `.` | 404 `{"error":"Failed to read file","upstreamStatus":404}` |
| omitted | 400 `{"error":"ideId and path query params are required"}` |

The `filename` parameter is optional and ignored on `/file`. On `/upload/file` the working
form is `path=/` plus `filename=<name>` — the two routes use the *same parameter name* for
*different* things.

---

## 9. Error envelopes

**Verified**:

| Situation | HTTP | tRPC `code` | `data.code` | message |
|---|---|---|---|---|
| `getFile` on a missing path | 500 | `-32603` | `INTERNAL_SERVER_ERROR` | `Failed to read IDE file nope.txt` |
| `addFile` with `path:"/"` | 400 | `-32600` | `BAD_REQUEST` | Zod issue array, `"File paths must stay inside the IDE project"`, path `["path"]` |
| `applyTransforms` with a stale version | 409 | `-32009` | `CONFLICT` | `Version mismatch pushing <file> at version <N>` |
| unknown procedure | 404 | `-32004` | `NOT_FOUND` | `No procedure found on path "<name>"` |
| no `Authorization` | 403 | `-32003` | – | `Not authorized to access this user project` |

The 400 body buries the useful part inside a **JSON string**: `error.message` is a
serialised Zod issue array and has to be `JSON.parse`d a second time.

---

## 10. Evidence index

| Claim | Status | Source |
|---|---|---|
| Route shapes and the `fileSystem[]` entry shape | **verified** | `.work/routeprobe.js`, `.work/shape.js` |
| `getFile` returns the **doc**, not the filestore | **verified** | `.work/storemodel4.js` (out-of-band upload) |
| `checkForNewerEditsInFilestore` flags filestore-newer divergence | **verified** | same probe: `false` → upload → `true` |
| `acceptFilestoreChanges` **pulls** the filestore into the doc | **verified** | same probe: doc `"AAAA\n"` → `"ZZZZZZ\n"`; and `.work/dupadd3.js` (11 → 0 bytes) |
| `addFile` ignores `content` | **verified** | file created empty |
| `addFile` leaves `teamsFilesItem: null` | **verified** | `.work/dupadd3.js` |
| `addFile` with an existing name **truncates the file on disk** while the API keeps the old content | **verified** | `.work/dupadd2.js`, `.work/dupadd3.js` (container: 11 → 0 bytes) |
| `addFile` with a leading `/` in `path` → 400 | **verified** | `.work/routeprobe.js` |
| `move` works across directories | **verified** | `.work/routeprobe.js` |
| the file list is root-level only | **verified** | file created in a dir absent from the root list |
| folder entries have `fileSystem:[]` and integer `version: 0` | **verified** | `.work/shape.js` |
| `contentType` is extension-derived | **verified** | `.work/ctype.js` (6 extensions) |
| delete leaves the collab doc behind (`getFile` still 200) | **verified** | `.work/routeprobe.js` |
| `getFile` on a missing file → 500 | **verified** | `.work/routeprobe.js` |
| upload does not create the doc; `ensureState` materialises it from the filestore | **verified** | `.work/storemodel2.js`, `.work/storemodel4.js` |
| the container sees the same files at `/root/JuiceMind/project` | **verified** | `.work/storemodel3.js` (`ls -la` inside the container) |
| the file list is a *root-level* view rather than a tree | **inferred** | consistent with the nested-file observation; the API may have a deeper mode we did not find |

---

## 11. Reproduce

`lib/files.js` wraps the whole layer:

```js
const files = require('./lib/files');
process.env.JUICEMIND_TOKEN = '<JWT>';
const ideId = '<IDE_ID>';

(async () => {
  await files.listFiles(ideId);                  // {success, fileSystem:[…]}
  await files.readFile(ideId, 'main.py');        // {content, version, contentType, …}
  await files.createFile(ideId, 'notes.txt');    // create (empty, no doc)
  await files.moveFile(ideId, 'notes.txt', 'notes2.txt');
  await files.deleteFile(ideId, 'notes2.txt');
  await files.mkdir(ideId, 'sub');
  await files.rmdir(ideId, 'sub');
})();
```

Raw, no library:

```bash
# list
curl -s -H "Authorization: Bearer $JUICEMIND_TOKEN" \
  "https://ide.juicemind.com/trpc/fileOperations.fetchFileSystem?batch=1&input=%7B%220%22%3A%7B%22ideId%22%3A%22$JUICEMIND_IDE_ID%22%7D%7D"

# read
curl -s -H "Authorization: Bearer $JUICEMIND_TOKEN" \
  "https://ide.juicemind.com/trpc/fileOperations.getFile?batch=1&input=%7B%220%22%3A%7B%22ideId%22%3A%22$JUICEMIND_IDE_ID%22%2C%22filepath%22%3A%22main.py%22%7D%7D"

# upload
curl -s -X POST -H "Authorization: Bearer $JUICEMIND_TOKEN" \
  -H "Content-Type: application/octet-stream" --data-binary @local.txt \
  "https://ide.juicemind.com/upload/file?ideId=$JUICEMIND_IDE_ID&path=%2F&filename=local.txt"

# download
curl -s -H "Authorization: Bearer $JUICEMIND_TOKEN" \
  "https://ide.juicemind.com/file?ideId=$JUICEMIND_IDE_ID&path=main.py" -o main.py
```

Scratch probes used for this document (all under `.work/`, gitignored):
`routeprobe.js` (dirs/move/delete/errors), `shape.js` (entry shapes), `ctype.js`
(contentType), `storemodel2-5.js` (store model), `dupadd2.js` / `dupadd3.js` (truncation).

---

## 12. Gotchas

1. **`getFile` returns the doc, not the file on disk.** If you need to know what the runner
   will execute, read the filestore — i.e. check `checkForNewerEditsInFilestore` first and
   reconcile before trusting `getFile`.
2. **A duplicate `addFile` silently empties the file.** The API keeps reporting the old
   content while the container sees 0 bytes. This is a *data-loss* trap; always remove
   first.
3. **Deleting a file does not remove its document**, so `getFile` keeps answering 200 for a
   path that no longer exists in the list.
4. **`addFile` ignores `content`** and creates no document. Use `/upload/file`, then
   `collab.ensureState`, then write through the doc.
5. **A leading `/` in `path` is a 400**, but `/upload/file` demands `path=/`. Same
   parameter name, opposite conventions.
6. **`contentType` lies about text.** `.py` files come back as `application/octet-stream`.
   Decide "is this text" from the extension or from `format`, not from `contentType`.
7. **The file list is root-level only.** Files inside a directory are invisible; walk the
   tree yourself via the raw byte routes if you need them.
8. **`version` means two different things** — float timestamps in the list, integer document
   versions in `getFile` / `collab.getState`.
9. **A missing file is a 500.** Do not treat it as an outage.
10. **Every mutation returns the new `fileSystem`** — trust it instead of re-listing.

---

## 13. Open questions

| Question | How to settle it |
|---|---|
| Is there a route that lists a directory's *contents* (the nested `fileSystem[]` array is always empty)? | Create a dir, put files in it, and look for a `getDir`/`listDir` procedure; fuzz names against the 404 message. |
| Does `removeDir` delete the files inside it, or only the folder entry? | Put a file in a dir, `removeDir`, then check the container. |
| Does `fileOperations.move` accept a `toPath` in a directory that does not exist yet? | Try `move` into a fresh dir name. |
| Is there a copy/duplicate operation distinct from `move`? | Fuzz `fileOperations.*` procedure names. |
| Why does the doc survive a delete — is it reaped later? | Re-read `collab.getState` for the deleted path minutes later. |
| Can `addFile` be made to create a document (a parameter we did not find)? | Inspect the IDE bundle for the `addFile` call site and its input schema. |
| Does `/upload/file` accept multiple files or a batch? | Try extra query parameters and a multipart body. |
| Is the root-level list a deliberate API contract or an artifact of the sandbox having no nested files at project creation? | Same as row 1. |

---

## 14. Cross-links

* [`23-fileio-write.md`](23-fileio-write.md) — the write path: `ensureState` → `getState` →
  `applyTransforms` → the container.
* [`07-filesystem.md`](07-filesystem.md) — the file model and field semantics.
* [`12-fileio.md`](12-fileio.md) — the earlier, shallower pass over the same routes.
* [`15-api-surface.md`](15-api-surface.md) — the full route inventory and error envelopes.
* [`13-full-system-map.md`](13-full-system-map.md) — where the file routes sit in the flow.
* [`05-subrunner.md`](05-subrunner.md) — why the container's copy of a file matters.
* [`16-runner-protocol.md`](16-runner-protocol.md) — the runner WebSocket used to inspect
  the container's copy.
