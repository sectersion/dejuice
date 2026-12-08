# 23 — Writing file content from outside the editor

**What this is.** The working procedure for changing the *content* of a file in a JuiceMind
project without using the browser editor — the exact tRPC calls, the exact change-set
encoding, and the verification that the change reached the container.

**Why it matters.** The IDE writes files through a CodeMirror 6 collaborative document
(`collab.applyTransforms`). If you want to script that — to patch a file, to seed a project,
to write a solution file and run it — you have to speak the same change-set dialect. The
dialect is **not** CodeMirror's own `ChangeSet` JSON, and getting it wrong produces a
misleading 409 that looks like a stale-version problem.

This file supersedes the earlier note that "content write = unsolved". It is solved; the
procedure below is verified end-to-end, including an md5 match against the bytes the
container actually sees.

All observations: our own account, project `6d282b4a-b389-405b-9ac8-470118b8763d`,
2026-12-08. **verified** = ran it and saw the result. **inferred** = deduced.

---

## 1. The procedure

Four steps. Steps 2–4 are the write; step 1 exists because a file created through
`fileOperations.addFile` or `/upload/file` has **no document**.

```js
// 1. make sure a collab document exists for the file
POST /trpc/collab.ensureState   { ideId, filepath }

// 2. read the current document + its version
GET  /trpc/collab.getState      { id: `${ideId}_${filepath}` }
     → { teamsFilesItem: { editorState: { doc }, version } }

// 3. push the whole document as one splice
POST /trpc/collab.applyTransforms {
  ideId, filepath, version,
  operationalTransformsJson: [{ effects: [], clientID: '7', changes: [[ <current doc length>, ...newText.split('\n') ] ] }]
}

// 4. (optional) verify: read back, and read the container's copy
GET  /trpc/fileOperations.getFile { ideId, filepath }
GET  /trpc/filestoreSync.checkForNewerEditsInFilestore { ideId, filepath }
```

`lib/files.js` implements exactly this (and adds a 409-retry loop):

```js
async function getCollabDoc(ideId, filepath) {
  const j = await trpcGet('collab.getState', [{ id: `${ideId}_${filepath}` }]);
  return j[0].result.data.teamsFilesItem; // null if the file was never opened
}

async function writeFile(ideId, filepath, content) {
  if (!content.endsWith('\n')) content += '\n';
  for (let attempt = 0; attempt < 5; attempt++) {
    const doc = await getCollabDoc(ideId, filepath);
    if (!doc) throw new Error(`no collab doc for ${filepath} (open it in UI once first)`);
    const version = doc.version;
    const oldLen = doc.editorState.doc.length;
    const changes = [[oldLen, ...content.split('\n')]];
    try {
      const j = await trpcPost('collab.applyTransforms', {
        ideId, version,
        operationalTransformsJson: [{ effects: [], clientID: '7', changes }],
        filepath,
      });
      return j[0].result.data;
    } catch (e) {
      if (String(e).includes('409') || String(e).includes('Version mismatch')) continue;
      throw e;
    }
  }
  throw new Error('writeFile: version conflict loop');
}
```

Note the trailing-newline normalisation: `writeFile` appends `\n` if missing, so
`content.split('\n')` ends with an empty string and the splice ends with `""` — which is how
the trailing newline is preserved.

---

## 2. The change-set dialect (verified)

`operationalTransformsJson` is an array of transform objects:

```json
[{"effects":[],"clientID":"7","changes":[[ <n>, "<line1>", "<line2>", … ]]}]
```

`changes` is an array of **parts**. Each part is either a bare number `n`, or an array
`[n, ...lines]`.

**The rule that matters:** `n` must equal the **current document length in characters**.
Any other value → **409**.

**What each part does (all verified against a live doc):**

| `changes` | result | doc after |
|---|---|---|
| `[[6,"X","Y","Z"]]` on a 6-char doc | 200 | `"X\nY\nZ"` |
| `[[6,"X","Y"]]` | 200 | `"X\nY"` |
| `[[6,"X"]]` | 200 | `"X"` |
| `[[6,""]]` | 200 | `""` (empty) |
| `[[6]]` | 200 | `""` (empty) |
| `[[7,"X",""]]` on a 6-char doc | **409** | unchanged |
| `[[6,"X",""],[1,"Y",""]]` (two parts) | **409** | unchanged |
| `[6]` (bare number, matches length) | 200 | unchanged |
| `[7]` (bare number, wrong length) | **409** | unchanged |

Reading of the results: a part `[n, ...lines]` **replaces** the `n` characters it covers
with `lines` joined by `\n`. A part with no `lines` deletes them. A bare `n` keeps the `n`
characters unchanged. **The whole document must be covered in one part** — a partial splice
that does not span the full length is a 409.

### This is *not* CodeMirror's `ChangeSet` JSON

`@codemirror/state`'s `ChangeSet.toJSON()` (verified against
`node_modules/@codemirror/state/dist/index.cjs`) uses the **opposite** convention:

| CodeMirror 6 `ChangeSet` JSON | meaning |
|---|---|
| `n` (bare number) | **delete** n characters |
| `[n]` | **keep** n characters |
| `[n, ...lines]` | **keep** n characters, then insert `lines` |

The JuiceMind server uses:

| JuiceMind | meaning |
|---|---|
| `n` (bare number) | **keep** n characters |
| `[n]` | **delete** n characters |
| `[n, ...lines]` | **delete** n characters, then insert `lines` |

So the two are mirror images in the bare-number / single-element cases. Encoding a
CodeMirror change set verbatim will produce the wrong document, or a 409.

### The 409 message is misleading

The conflict body is:

```json
{"error":{"message":"Version mismatch pushing <file> at version <N>","code":-32009,
          "data":{"code":"CONFLICT","httpStatus":409,"path":"collab.applyTransforms"}}}
```

`<N>` is the version **you sent**, and the message says "version mismatch" — but the 409 is
raised for a malformed change set just as readily as for a stale version. **Always re-read
`collab.getState` and recompute the length before assuming your version was stale.**

**Verified:** a 409 was returned for a change set whose `n` was wrong *even though the
version had just been read* and was current.

---

## 3. Why `ensureState` is step 1

`collab.ensureState` **materialises** a document for a file that does not have one, and
seeds it from the **filestore** copy (verified: after uploading `AAAA\n`, `getState` returned
`teamsFilesItem: null`, and after `ensureState` it returned `"AAAA\n"` at version 1).

Without it, `collab.getState` returns `teamsFilesItem: null` and `applyTransforms` has
nothing to patch — this is what `lib/files.js` means with *"open it in UI once first"*.
Opening the file in the IDE would create the document too, but the API route does it
headlessly.

| file origin | `collab.getState` before `ensureState` | after `ensureState` |
|---|---|---|
| `fileOperations.addFile` | `null` | doc with **empty** content |
| `/upload/file` | `null` | doc with the **uploaded** content |
| a file opened in the IDE | doc | (already there) |

---

## 4. What the write does to the two stores

This is the part that the earlier notes got wrong, so it is worth stating carefully.

| after `applyTransforms` | state | verified |
|---|---|---|
| the collab doc | **updated**, version +1 | yes |
| `fileOperations.getFile` | returns the **new** content | yes |
| the filestore | **updated** — asynchronously, within ~1 s | yes |
| `checkForNewerEditsInFilestore` | `false` (no divergence) | yes |
| the container's `/root/JuiceMind/project/<file>` | **new bytes** | yes (md5 match) |
| `filestoreSync.acceptFilestoreChanges` | **not required** | yes |

**The document write propagates to the container on its own.** Verified experiment
(`.work/storemodel3.js`):

| | before | after |
|---|---|---|
| file size in the container | 5 bytes | 9 bytes |
| content | `AAAA` | `BBBBBBBB` |
| md5 | `ae5b468c7707a1f3d36c49b1fe2ef850` | `3146ccde937d6b13f4fece756b679817` |

And in a **running** container (`.work/syncprobe.js` + the shell tool), the same file was
read twice inside the live container:

```
BEFORE=AAAA
AFTER=BBBBBBBB
```

— i.e. the change was visible **within ~8 s** of the `applyTransforms` call, without ever
calling `acceptFilestoreChanges`.

> **Correction to a claim made in the task brief.** The brief said "the runner copies the
> file-store copy (`fileOperations.getFile`) at run start, so a change that only lands in the
> collab doc does not change what runs". Measured: **both halves are wrong.**
> (a) `fileOperations.getFile` does **not** read the filestore — it reads the **doc**
> (§6 below); and (b) a change that lands in the doc **does** change what runs — the filestore
> picks it up within about a second and the container sees the new bytes.
> The second half of the brief's claim (b) — that `applyTransforms` works when you push the
> whole document as one splice with a version from a fresh `collab.getState` — is
> **confirmed**.

---

## 5. `filestoreSync.acceptFilestoreChanges` is the *pull* direction

This route does the opposite of `applyTransforms`: it replaces the **doc** with the
**filestore** copy. Use it when the filestore has newer edits than the doc — for example
after someone edited the file outside the editor.

**Verified.** After uploading `ZZZZZZ\n` over a file whose doc said `AAAA\n`:

| step | doc | `getFile` | `checkForNewerEditsInFilestore` |
|---|---|---|---|
| after the upload | `AAAA\n` v1 | `AAAA\n` | **`true`** |
| after `acceptFilestoreChanges` | `ZZZZZZ\n` v2 | `ZZZZZZ\n` | `false` |

Response body:

```json
{"success":true,"message":"…","metadata":{
  "originalContentLength":5,"newContentLength":7,"versionIncrement":1,"appliedVersion":2}}
```

**The pull can destroy content.** In the duplicate-`addFile` case the filestore had been
truncated to 0 bytes, so accepting the filestore changes replaced a 11-byte document with
`""` (`originalContentLength: 11, newContentLength: 0`). Always read
`checkForNewerEditsInFilestore` before accepting, and check `metadata.newContentLength`
against what you expect.

---

## 6. `getFile` reads the doc, not the disk

Restated here because it is the fact that makes the whole model coherent — the full
argument, with the experiment, is in [`22-fileio.md`](22-fileio.md) §2.

* `fileOperations.getFile` → the **doc**.
* `filestoreSync.checkForNewerEditsInFilestore` → `true` when the **filestore** has newer
  edits than the doc.
* The container → the **filestore**.

Verified proof: upload `AAAA\n`, `ensureState` (doc v1 = `AAAA\n`), then upload `ZZZZZZ\n`
over the same name. `getFile` still returned `AAAA\n` v1 while `newerEditsInFilestore` was
`true`. Only `acceptFilestoreChanges` moved the doc to `ZZZZZZ\n`.

---

## 7. Error envelopes seen on the write path

**Verified:**

| Situation | HTTP | `code` | `data.code` | body detail |
|---|---|---|---|---|
| `n` ≠ current doc length | 409 | `-32009` | `CONFLICT` | `Version mismatch pushing <file> at version <N>` |
| more than one part in `changes` | 409 | `-32009` | `CONFLICT` | same message |
| a number in a string slot, e.g. `[[0,5,"XX",""]]` | 400 | `-32600` | `BAD_REQUEST` | Zod `invalid_union`, path `["operationalTransformsJson",0,"changes",0,1]` |
| an LF inside one string, e.g. `[[6,"a\nb"]]` | 400 | `-32600` | `BAD_REQUEST` | Zod `invalid_format`, pattern `/^[^\n]*$/`, path `["operationalTransformsJson",0,"changes",0,1]`, message **"Split inserted text at LF newlines into separate line strings"** |
| `clientID` missing | 400 | `-32600` | `BAD_REQUEST` | Zod issue at path `["operationalTransformsJson",0,"clientID"]` |

The LF error is the server telling you the rule it wants: **one array element per line**.
That is why `content.split('\n')` is the right encoder.

---

## 8. Reproduce

```js
// .work/write-demo.js
const t = require('./live-token.json');     // { token, ideId }
const IDE = 'https://ide.juicemind.com/trpc';

async function GET(route, input) {
  const r = await fetch(`${IDE}/${route}?batch=1&input=` + encodeURIComponent(JSON.stringify({ 0: input })), {
    headers: { Authorization: 'Bearer ' + t.token },
  });
  return { status: r.status, body: JSON.parse(await r.text()) };
}
async function POST(route, input) {
  const r = await fetch(`${IDE}/${route}?batch=1`, {
    method: 'POST',
    headers: { 'content-type': 'application/json', Authorization: 'Bearer ' + t.token },
    body: JSON.stringify({ 0: input }),
  });
  return { status: r.status, body: JSON.parse(await r.text()) };
}

const FILE = 'demo-write.py';
const NEW  = 'print("hello from a script")\n';

(async () => {
  // 1. document must exist
  console.log('ensureState', (await POST('collab.ensureState', { ideId: t.ideId, filepath: FILE })).status);

  // 2. read version + current length
  const g = await GET('collab.getState', { id: `${t.ideId}_${FILE}` });
  const item = g.body[0].result.data.teamsFilesItem;
  const len = item.editorState.doc.length;

  // 3. push the whole document
  const r = await POST('collab.applyTransforms', {
    ideId: t.ideId, filepath: FILE, version: item.version,
    operationalTransformsJson: [{ effects: [], clientID: '7', changes: [[len, ...NEW.split('\n')]] }],
  });
  console.log('applyTransforms', r.status, JSON.stringify(r.body));

  // 4. verify
  await new Promise((s) => setTimeout(s, 2000));
  console.log('getFile', JSON.stringify((await GET('fileOperations.getFile', { ideId: t.ideId, filepath: FILE })).body[0].result.data));
  console.log('newerEdits', JSON.stringify((await GET('filestoreSync.checkForNewerEditsInFilestore', { ideId: t.ideId, filepath: FILE })).body[0].result.data));
})();
```

The container-side check is `tools/gshell.js` — run a command in a live container and read
its output (it takes the token and the project id from the environment):

```bash
JUICEMIND_TOKEN=<JWT> JUICEMIND_IDE_ID=<ideId> \
  node tools/gshell.js "md5sum /root/JuiceMind/project/demo-write.py; cat /root/JuiceMind/project/demo-write.py"
```

**Gotcha when scripting the container check:** do not use a literal sentinel string in the
command. The terminal echoes the command back, so a literal like `__CAT_xxx` matches the
*echo* rather than the output. Use a generated token instead — `echo MARK$(date +%s%N)` —
and match `/MARK\d{10,}/`. (`tools/gshell.js` solves this internally by generating its
sentinel at runtime.)

---

## 9. Gotchas

1. **The change-set encoding is inverted relative to CodeMirror.** A CodeMirror
   `ChangeSet` pasted verbatim writes the wrong document. See §2.
2. **`n` must equal the current doc length.** Not the new length, not the old content
   length in bytes — the **character** length of the document as it stands. Use
   `doc.length`, not `Buffer.byteLength`.
3. **The 409 message does not mean what it says.** "Version mismatch" is also raised for a
   malformed change set. Re-read the state and recompute before assuming staleness.
4. **Always retry 409 with a fresh `getState`.** Even a version read milliseconds earlier
   can 409 — the server may have moved the doc on. `lib/files.js` retries 5 times.
5. **Split on `\n` yourself.** A newline inside one string element is a 400 with a helpful
   message.
6. **`ensureState` is mandatory for a file that was never opened.** Otherwise
   `teamsFilesItem` is `null` and there is nothing to patch.
7. **Do not call `acceptFilestoreChanges` after a write.** It is the *pull* direction and
   will overwrite your new content with the on-disk copy — which, if the disk was truncated
   by a stray `addFile`, is empty.
8. **Never `addFile` on a name that exists.** It truncates the file on disk to 0 bytes
   while the API keeps reporting the old content (`22-fileio.md` §5.2).
9. **`writeFile` normalises the trailing newline.** If you use it, the file always ends with
   `\n` — a file you wanted to end without one will get one.
10. **`clientID` is required** and is an arbitrary string; the server does not validate it
    against the editor's real client id.

---

## 10. Open questions

| Question | How to settle it |
|---|---|
| Does the server accept a genuine CodeMirror `ChangeSet` (from `ChangeSet.fromJSON`) if the numbers are right, i.e. is the dialect only a serialisation detail? | Encode a real `ChangeSet` and compare the resulting doc against the JuiceMind encoding of the same edit. |
| Is the server's dialect stable across versions, or is it a snapshot of one editor build? | Check the version of the frontend bundle's `@codemirror/state` and compare its `toJSON` with the observed behaviour. |
| What is `effects` for? | Omit it and see whether the schema accepts the transform; then try a non-empty array and look for a validation message naming the allowed shape. |
| Is `clientID` used for conflict resolution / authorship? | Write with two different `clientID`s and see whether the doc records the author. |
| Does `applyTransforms` support a real incremental edit (a splice that touches only part of the document)? | Try a part whose `n` covers only a prefix — we saw a 409, but a correctly-spliced incremental edit was not attempted. |
| How long does the filestore take to catch up? We measured "within ~1 s" and "visible in ~8 s" in a running container, but not the distribution. | Poll `checkForNewerEditsInFilestore` and the container's md5 every 100 ms after a write. |
| Is there a server-side "save" that the editor issues separately from `applyTransforms`? | Capture the network log of the IDE while typing and saving (`research/17` has the hook pattern). |
| Is there a route that writes content directly to the filestore (bypassing the doc)? | `fileOperations.addFile` accepts a `content` field but ignores it — check whether another route honours it. |

---

## 11. Cross-links

* [`22-fileio.md`](22-fileio.md) — the file layer: listing, creating, moving, deleting, and
  the two-store model.
* [`16-runner-protocol.md`](16-runner-protocol.md) — the runner WebSocket used to verify the
  container's copy of a file.
* [`13-full-system-map.md`](13-full-system-map.md) — where the file layer sits in the flow.
* [`15-api-surface.md`](15-api-surface.md) — full route inventory and error envelopes.
* [`12-fileio.md`](12-fileio.md) — the earlier, shallower pass over the same routes.
* [`07-filesystem.md`](07-filesystem.md) — the file model and field semantics.
