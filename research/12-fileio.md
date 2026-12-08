# File IO

One-line: every way to get bytes into and out of a JuiceMind project — list, read, download, upload, create, move, delete — plus the one write path that actually changes file content.

Why it matters: the runner executes whatever is in the filestore, so writing a file is how you change what code runs. Everything else (list, read, upload) exists to get content in and verify it landed. This is the operational half of [07-filesystem.md](07-filesystem.md), which describes the model.

All operations below were run against our own project on 2026-12-07.

## Route table

| Operation | Method + route | Body / query | Result |
|---|---|---|---|
| List | GET `/trpc/fileOperations.fetchFileSystem` | `{"0":{"ideId":…}}` | `{success, fileSystem:[{type,name,isSynced,version,updatedAt}]}` |
| Read (text) | GET `/trpc/fileOperations.getFile` | `{"0":{"ideId":…,"filepath":…}}` | `{ideId, filepath, format, content, contentType, version}` |
| Download (raw) | GET `/file` | `?ideId=…&path=<relative path>` | raw bytes, `application/octet-stream` |
| Upload (raw) | POST `/upload/file` | `?ideId=…&path=/&filename=<name>`, raw body | `{success, fileSystem}` |
| Create | POST `/trpc/fileOperations.addFile` | `{"0":{"ideId":…,"filename":…,"path":""}}` | `{success, fileSystem}` |
| Delete | POST `/trpc/fileOperations.removeFile` | `{"0":{"ideId":…,"filepath":…}}` | `{success, fileSystem}` |
| Rename/move | POST `/trpc/fileOperations.move` | `{"0":{"ideId":…,"fromPath":…,"toPath":…}}` | `{success, fileSystem}` |
| Mkdir | POST `/trpc/fileOperations.addDir` | `{"0":{"ideId":…,"dirpath":…}}` | `{success, fileSystem}` |
| Rmdir | POST `/trpc/fileOperations.removeDir` | `{"0":{"ideId":…,"dirpath":…}}` | `{success, fileSystem}` |
| Write content | POST `/trpc/collab.applyTransforms` | `{"0":{"ideId":…, "version":…, "operationalTransformsJson":[…], "filepath":…}}` | `{success:true}` |

**Verified** — every mutating route answers with the *whole* updated file list, so a single call both performs the operation and returns the new state. No read-back call is needed:

```json
{"result":{"data":{"success":true,"fileSystem":[
  {"type":"file","name":"main.py","isSynced":true,"version":1796690456911.231,"updatedAt":1796690456911.231}
]}}}
```

## Upload

**verified** live:

```http
POST https://ide.juicemind.com/upload/file?ideId=<ideId>&path=%2F&filename=dejuice-probe-2.txt
Authorization: Bearer <JWT>
Content-Type: application/octet-stream

probe-2
```

→ `200`, `content-type: application/json`:

```json
{"success":true,"fileSystem":[
  {"isSynced":true,"name":"dejuice-probe-2.txt","type":"file","version":1796690135475.4834,"updatedAt":1796690135475.4834},
  {"isSynced":true,"name":"main.py","type":"file","version":1796686858090.9312,"updatedAt":1796686858090.9312}]}
```

The uploaded file appears in the list with `isSynced:true` and a fresh float timestamp. `tools/upload_test.py` is a ready-made canary uploader (token via `JUICEMIND_ID_TOKEN` env, never committed).

**Important — upload creates a writable collab document.** After the upload above, `collab.getState` for that file returned:

```json
{"teamsFilesItem":{"editorState":{"doc":"probe-2\n","comments":[],"selection":{"main":0,"ranges":[{"head":0,"anchor":0}]}},"version":1}}
```

So an uploaded file can be edited programmatically straight away. By contrast, a file created with `fileOperations.addFile` has `teamsFilesItem: null` — **verified** live — and therefore no writable document.

## Download

**verified** live:

```http
GET https://ide.juicemind.com/file?ideId=<ideId>&path=main.py
→ 200, content-type: application/octet-stream, content-length: 2734
```

| `path` value | Result |
|---|---|
| `main.py` | `200`, raw bytes |
| `%2F` | `400` `{"error":"Failed to read file","upstreamStatus":400}` |
| `/main.py` | `400` same |
| `.` | `404` `{"error":"Failed to read file","upstreamStatus":404}` |
| *(omitted)* | `400` `{"error":"ideId and path query params are required"}` |

The `filename` parameter is optional and ignored.

## Create, move, delete

**verified** live:

| Call | Result |
|---|---|
| `addFile {ideId, filename:"probe-dir-file.txt", path:""}` | `200 {success:true, fileSystem}` — the file appears, `isSynced:true` |
| `addFile {…, path:"/"}` | `400` — zod issue, `"File paths must stay inside the IDE project"`, path `["path"]` |
| `addDir {ideId, dirpath:"probedir"}` | `200 {success:true, fileSystem}` |
| `removeDir {ideId, dirpath:"probedir"}` | `200 {success:true, fileSystem}` |
| `removeFile {ideId, filepath:"dejuice-probe-2.txt"}` | `200 {success:true, fileSystem}` — entry gone from the list |
| `move {ideId, fromPath:"main.py", toPath:"main2.py"}` | `200 {success:true, fileSystem}` — rename works (verified in the earlier pass: `main.py` → `main2.py` → `main.py`) |

**Gotcha — `addFile` ignores `content`.** The parameter is accepted but the new file is created empty and, crucially, without a collab document. To create a file *with* content, upload it (see above) or write it through `collab.applyTransforms` after opening it in the editor once.

## Writing content programmatically

**verified** live, 2026-12-07: `collab.applyTransforms` with a full-replace change set:

```json
{"0":{"ideId":"<ideId>","version":5,
 "operationalTransformsJson":[{"effects":[],"clientID":"7","changes":[[2734,"line one","line two",""]]}],
 "filepath":"main.py"}}
```

→ `200 {"result":{"data":{"success":true}}}`, and `getFile` afterwards returned the identical content with `version` bumped from `5` to `6`.

The change format is CodeMirror's `ChangeSet` JSON: `[[oldLength, ...newLines]]` means "delete everything, insert these lines". The full rules, the `\n` handling, the version-conflict retry and the "open the file once first" requirement are in [23-fileio-write.md](23-fileio-write.md).

`lib/files.js writeFile(ideId, filepath, content)` implements read-version → applyTransforms with a 5× retry on `409`:

```js
const files = require('./lib/files');
process.env.JUICEMIND_TOKEN = '<JWT>';
files.writeFile('<ideId>', 'main.py', 'print("hello")\n').then(console.log);
```

## Error shapes

**verified**:

| Situation | Status | Body |
|---|---|---|
| `getFile` on a missing path | **500** | `{"error":{"message":"Failed to read IDE file nope.txt","code":-32603,"data":{"code":"INTERNAL_SERVER_ERROR","httpStatus":500,"path":"fileOperations.getFile"}}}` |
| `addFile` with `path:"/"` | 400 | zod issue array, `"File paths must stay inside the IDE project"` |
| no `Authorization` | 403 | `"Not authorized to access this user project"` (see [06-mintticket.md](06-mintticket.md)) |
| `applyTransforms` with a stale version | 409 | version mismatch — retry with a fresh `collab.getState` |

## Evidence

**verified** — reproduced with `lib/files.js` and `tools/upload_test.py`:

```
node -e "const f=require('./lib/files'); const t=require('./.work/token.json');
  process.env.JUICEMIND_TOKEN=t.token;
  (async()=>{ console.log(JSON.stringify(await f.listFiles(t.ideId)));
              console.log(JSON.stringify((await f.readFile(t.ideId,'main.py')).version));
              console.log(JSON.stringify(await f.getCollabDoc(t.ideId,'probe-dir-file.txt'))); })()"
```

**verified** — the upload canary: after `python tools/upload_test.py`, `fetchFileSystem` listed `canary-local.txt` with `isSynced:true` and a float `version`.

**verified** — the write round trip: `writeFile` with the file's own content returned `{"success":true}` and moved the document version 5 → 6 with byte-identical content.

**inferred** — that the float `version`/`updatedAt` fields are the filestore's write timestamps (sub-millisecond float epoch), not counters; see [07-filesystem.md](07-filesystem.md).

## Reproduce

```js
// lib/files.js — the whole file layer
process.env.JUICEMIND_TOKEN = '<JWT>';
const files = require('./lib/files');
const ideId = '<ideId>';

(async () => {
  await files.listFiles(ideId);                 // read
  await files.readFile(ideId, 'main.py');       // read
  await files.createFile(ideId, 'notes.txt');   // create (empty, no doc)
  await files.writeFile(ideId, 'main.py', 'x\n'); // write content
  await files.moveFile(ideId, 'notes.txt', 'notes2.txt');
  await files.deleteFile(ideId, 'notes2.txt');
  await files.mkdir(ideId, 'sub'); await files.rmdir(ideId, 'sub');
})();
```

Raw upload, no library:

```bash
curl -s -X POST \
  -H "Authorization: Bearer $JUICEMIND_TOKEN" \
  -H "Content-Type: application/octet-stream" \
  --data-binary @local.txt \
  "https://ide.juicemind.com/upload/file?ideId=$JUICEMIND_IDE_ID&path=%2F&filename=local.txt"
```

Raw download:

```bash
curl -s -H "Authorization: Bearer $JUICEMIND_TOKEN" \
  "https://ide.juicemind.com/file?ideId=$JUICEMIND_IDE_ID&path=main.py" -o main.py
```

## Gotchas

- **`path` means different things on the two raw routes.** `/upload/file` wants `path=/` plus `filename`; `/file` wants a *relative* path and ignores `filename`.
- **`addFile` silently drops `content`.** The file is created empty. Use upload, or open the file in the editor once and then use `collab.applyTransforms`.
- **A missing file is a 500.** Do not treat a 500 from `getFile` as a server outage.
- **`getFile` derives `contentType` from the extension**, and `.py` — the language every sandbox runs — comes back as `application/octet-stream`. `.txt`/`.md`/`.json`/`.js` get their real MIME types. Decode by extension, not by content type; the full table is in [22-fileio.md](22-fileio.md).
- **`version` has two meanings** — float timestamp in the file list, integer document version in `getFile`/`collab.getState`.
- **`applyTransforms` needs the current document version.** Read it with `collab.getState` immediately before, and retry on 409; the browser can bump it under you.
- **`\n` must be split into separate line strings** in the change set, and the new text must end with `\n`.
- **Uploads are visible immediately but writes need the document.** `isSynced:true` in the list does not mean the content is editable.

## Open questions

- Whether `addFile` can be made to create a document (a parameter we did not find, or a different route).
- Whether there is a "create file with content" route beyond upload + applyTransforms.
- Whether `/upload/file` accepts a multi-file batch or a path with sub-directories (we always used `path=/`).
- Whether `fileOperations.move` can move across directories or only rename.
- How nested folders appear in `fileSystem[]` (the list is flat in every capture).
- Whether a delete leaves the collab document behind (we deleted files and never re-checked `collab.getState`).

## See also

- [07-filesystem.md](07-filesystem.md) — the file model and field semantics
- [22-fileio.md](22-fileio.md) — the deeper investigation (route discovery, collab doc model)
- [23-fileio-write.md](23-fileio-write.md) — the `applyTransforms` write path in detail
- [00-api-surface.md](00-api-surface.md) — the route inventory
- [05-subrunner.md](05-subrunner.md) — why writing a file changes what runs
