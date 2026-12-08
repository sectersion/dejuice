# Filesystem model

One-line: how JuiceMind stores a project's files — the file list route, the read route, the version/timestamp fields that drive syncing, and the two non-tRPC routes for raw bytes.

Why it matters: the IDE's "virtual filesystem" is the only channel between the browser and the runner. If you cannot list, read and write it, you cannot change what code executes. The fields here (`isSynced`, `version`, `updatedAt`) are also the dirty-check mechanism, so they matter even if you only care about listing.

All calls are against our own project.

## Listing

**verified** (live 2026-12-07):

```http
GET https://ide.juicemind.com/trpc/fileOperations.fetchFileSystem?batch=1&input=%7B%220%22%3A%7B%22ideId%22%3A%22%3CideId%3E%22%7D%7D
Authorization: Bearer <JWT>
```

```json
{"result":{"data":{"success":true,"fileSystem":[
  {"type":"file","name":"main.py","isSynced":true,"version":1796686858090.9312,"updatedAt":1796686858090.9312}
]}}}
```

| Field | Type | Meaning |
|---|---|---|
| `success` | bool | always `true` on a 200 |
| `fileSystem[]` | array | flat list of entries — **no parent/child nesting** |
| `fileSystem[].type` | `"file"` \| `"folder"` | |
| `fileSystem[].name` | string | base name, no directory part in our captures |
| `fileSystem[].isSynced` | bool | whether the entry is present in the filestore |
| `fileSystem[].version` | float | epoch **milliseconds** with sub-millisecond precision (e.g. `1796686858090.9312`) |
| `fileSystem[].updatedAt` | float | same scale as `version`; equal to `version` in every capture we made |

`version` and `updatedAt` are not counters — they are timestamps. `1796686858090.9312` ms is 2026-12-08T00:20:58.090Z, and it moved forward by exactly the time between our two edits.

**inferred** — that the list is flat because the API returns only the project root's immediate children; nested folders were never present in our sandbox. `fileOperations.addDir` accepts a `dirpath`, so a tree is expressible, but we never created one and cannot say how the list represents depth.

## Reading a file

**verified**:

```http
GET https://ide.juicemind.com/trpc/fileOperations.getFile?batch=1&input=%7B%220%22%3A%7B%22ideId%22%3A%22%3CideId%3E%22%2C%22filepath%22%3A%22main.py%22%7D%7D
```

```json
{"result":{"data":{
  "ideId":"<ideId>","filepath":"main.py","format":"text",
  "content":"…file bytes as a string…",
  "contentType":"application/octet-stream","version":5}}}
```

| Field | Value in our captures |
|---|---|
| `format` | `"text"` (a `.py` file) |
| `contentType` | **derived from the file extension** — `.txt` → `text/plain; charset=utf-8`, `.md` → `text/markdown`, `.json` → `application/json`, `.js` → `application/javascript`; **`.py` and extensionless files → `application/octet-stream`** |
| `version` | integer, the *collab document* version, not the float timestamp used in the file list |

Note the two different `version` scales: the file list uses a float epoch timestamp, `getFile` returns an integer document version. They are not interchangeable.

**verified** — a missing file is a `500`, not a `404`:

```json
{"error":{"message":"Failed to read IDE file nope.txt","code":-32603,
          "data":{"code":"INTERNAL_SERVER_ERROR","httpStatus":500,"path":"fileOperations.getFile"}}}
```

## Raw bytes: two non-tRPC routes

**verified** — the IDE host also serves the file bytes directly, outside `/trpc`:

| Route | Method | Query | Body | Response |
|---|---|---|---|---|
| `/upload/file` | POST | `ideId`, `path`, `filename` | raw bytes, `Content-Type: application/octet-stream` | `{"success":true,"fileSystem":[…]}` |
| `/file` | GET | `ideId`, `path` | – | raw bytes, `Content-Type: application/octet-stream` |

```http
GET https://ide.juicemind.com/file?ideId=<ideId>&path=main.py
→ 200, content-type: application/octet-stream, 2 734 bytes
```

**Gotcha — `path` is project-relative.** `path=main.py` works; `path=%2F` and `path=/main.py` both return `{"error":"Failed to read file","upstreamStatus":400}`. The `filename` parameter is optional and ignored on `/file`. On `/upload/file` the working form is `path=/` with `filename=<name>`.

Full upload/download/write behaviour is in [12-fileio.md](12-fileio.md).

## The collab document behind each file

**verified** — every file that has been opened in the editor also has a Yjs/CodeMirror document, reachable as:

```http
GET https://ide.juicemind.com/trpc/collab.getState?batch=1&input=%7B%220%22%3A%7B%22id%22%3A%22%3CideId%3E_main.py%22%7D%7D
```

```json
{"result":{"data":{"teamsFilesItem":{
  "editorState":{"doc":"…","comments":[],"selection":{"main":0,"ranges":[{"head":0,"anchor":0}]}},
  "version":5}}}}
```

The document id is `` `${ideId}_${filepath}` ``. `teamsFilesItem` is `null` for files that have never been opened in the editor — **verified**: a file created through `fileOperations.addFile` had `teamsFilesItem: null`, while a file created through `/upload/file` had a document containing exactly the uploaded bytes.

This distinction decides how you write a file. See [23-fileio-write.md](23-fileio-write.md).

## Sync state

**verified**:

```http
GET https://ide.juicemind.com/trpc/filestoreSync.checkForNewerEditsInFilestore?batch=1&input=%7B%220%22%3A%7B%22ideId%22%3A%22%3CideId%3E%22%2C%22filepath%22%3A%22main.py%22%7D%7D
```

```json
{"result":{"data":{"newerEditsInFilestore":false}}}
```

The IDE polls this per open file to decide whether the filestore has a newer copy than the editor's buffer.

**verified** — a write through the API bumps both the collab document version and the file list timestamp:

| Before | After |
|---|---|
| `getFile` version 5, list `version` `1796686858090.9312` | `getFile` version 6, list `version` `1796690456911.231` |

## Project record

**verified** — the companion route that describes the project (not the file list):

```http
GET https://ide.juicemind.com/trpc/get?batch=1&input=%7B%220%22%3A%7B%22projectId%22%3A%22%3CideId%3E%22%7D%7D
```

```json
{"result":{"data":{"exists":true,"id":"<ideId>","data":{
  "type":"pythonvm","chosenProjectLanguageByUser":"pythonvm",
  "entryPointFilePath":null,"websiteId":"<websiteId>","userId":"<uid>",
  "itemType":"sandbox","name":"<name>","hasInitialized":true,
  "createdAt":{"_seconds":…,"_nanoseconds":…}}}}}
```

Note it takes `projectId`, while the file routes take `ideId`. `type` and `chosenProjectLanguageByUser` are the same value in our sandbox; `entryPointFilePath` is `null` even though the runner always runs `main.py`.

## Evidence

**verified** — reproduced 2026-12-07 with `lib/files.js`:

```
node -e "const f=require('./lib/files'); const t=require('./.work/token.json');
  process.env.JUICEMIND_TOKEN=t.token;
  f.listFiles(t.ideId).then(x=>console.log(JSON.stringify(x)))"
```

**verified** — the upload route creating a *writable* collab document: a file uploaded via `/upload/file` with body `probe-2\n` had `collab.getState` returning `{"editorState":{"doc":"probe-2\n",…},"version":1}`, while a file created via `fileOperations.addFile` had `teamsFilesItem: null`.

**inferred** — that `version`/`updatedAt` are the filestore's own write timestamps rather than a monotonically increasing counter: they are floats with sub-millisecond digits, which a counter would not have.

## Reproduce

```js
const files = require('./lib/files');
process.env.JUICEMIND_TOKEN = '<JWT>';

(async () => {
  const ideId = '<ideId>';
  console.log(await files.listFiles(ideId));                 // {success, fileSystem:[…]}
  console.log(await files.readFile(ideId, 'main.py'));       // {content, version, …}
  console.log(await files.getCollabDoc(ideId, 'main.py'));   // {editorState, version} | null
})();
```

Raw bytes, no library:

```bash
curl -s -H "Authorization: Bearer $JUICEMIND_TOKEN" \
  "https://ide.juicemind.com/file?ideId=$JUICEMIND_IDE_ID&path=main.py" -o main.py
```

## Gotchas

- **Two different `version` scales.** `fileSystem[].version` is a float epoch timestamp; `getFile.version` and `collab.getState.version` are integer document versions. Comparing them is a bug.
- **`getFile` returns `500` for a missing file.** Not `404`. A "file not found" is a server error here.
- **`contentType` follows the extension, not the content.** `.txt`, `.md`, `.json` and `.js` come back as their real MIME types; **`.py` — the language every sandbox runs — comes back as `application/octet-stream`**, as does an extensionless file. Do not branch on it to decide whether the content is text; decode by extension, or use `format`. (Corrected: an earlier version of this file said it was *always* octet-stream. The full table is in [22-fileio.md](22-fileio.md).)
- **`path` on `/file` is relative, `path` on `/upload/file` is `/`.** The two routes disagree about the meaning of the same parameter name.
- **The file list is flat** and we have never seen a folder entry. `fileOperations.addDir` exists, so nesting is possible, but the list shape for nested files is unverified.
- **`ideId` for file routes, `projectId` for `get`/`updateWebsiteId`.** Mixed naming, zod-validated, so a mistake surfaces as a 400 with a field path.
- **`teamsFilesItem: null` means "never opened in the editor"** — you cannot write such a file with `collab.applyTransforms`. Uploading it works; `fileOperations.addFile` does not create a document.

## Open questions

- How nested folders appear in `fileSystem[]` (flat with a path in `name`? a separate tree?).
- Whether `fileOperations.addFile` can create a *documented* file if the `content` parameter is honoured — it is currently ignored.
- Whether there is a route to read a file's binary content other than `/file`.
- What the `type:"folder"` entry's `version`/`updatedAt` look like.
- Whether `checkForNewerEditsInFilestore` accepts a folder or a list of paths.

## See also

- [00-api-surface.md](00-api-surface.md) — the route inventory
- [12-fileio.md](12-fileio.md) — upload, download, move, delete, and programmatic writes
- [23-fileio-write.md](23-fileio-write.md) — the `collab.applyTransforms` write path
- [22-fileio.md](22-fileio.md) — the deeper fileIO investigation
- [13-full-system-map.md](13-full-system-map.md) — where the file routes sit in the whole flow
