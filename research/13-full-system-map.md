# 13 — JuiceMind full system map

**What this is:** the top-level map of the platform — every host, who owns what, and how a
browser click turns into a sandboxed container running user code. Everything else in
`research/` is a zoom-in on one node of this graph.

**Why it matters:** JuiceMind is four independent backends behind four different DNS names plus
a Firebase project, wired together by a `Bearer` token and a 60-second ticket. Nothing is
discoverable from one host. Mapping the seams (which host owns which route) is what makes the
other documents possible.

All claims below are marked **verified** (we ran the command and saw the output) or
**inferred** (deduced, with the reasoning stated). Captured live on 2026-12-08 against our own
account.

---

## 1. Host inventory

| Host | Role | Fronted by | DNS (verified 2026-12-08) |
|---|---|---|---|
| `juicemind.com` | marketing site | Cloud CDN | — |
| `play.juicemind.com` | **the IDE app** — Next.js App Router + tRPC under `/api/*` | Google Frontend | A `35.190.113.234`, no CNAME |
| `classes.juicemind.com` | same backend, classes-oriented routes | Google Frontend | A `8.233.99.33`, no CNAME |
| `ide.juicemind.com` | **IDE tRPC backend** — files, collab, tickets | Google Frontend | A `34.128.177.102`, no CNAME |
| `admin-api.juicemind.com` | site settings + session watchlist | Google Frontend | CNAME `ghs.googlehosted.com`, A `192.178.128.121` |
| `code-runner.juicemind.com` | **WS runner, headless** (no X display) | Google LB | CNAME `ghs.googlehosted.com`, A `172.217.216.121` |
| `code-runner-graphics.juicemind.com` | **WS runner, graphics** (X + VNC) | Google LB | CNAME `ghs.googlehosted.com`, A `192.178.128.121` |
| `juicemind-sandbox-prod-1043717487308.us-central1.run.app` | sandbox listing service | Cloud Run | A `34.143.76–79.2` (8 addrs) |
| `identitytoolkit.googleapis.com` | Firebase email/password sign-in + account lookup | Google | — |
| `securetoken.googleapis.com` | Firebase token refresh | Google | — |
| `firebaseinstallations.googleapis.com`, `firebaseremoteconfig.googleapis.com` | Firebase install ID + remote config | Google | — |
| `tawk.to` / `embed.tawk.to` | third-party support chat widget | — | — |

**Verified:** the DNS table above came from `node -e "dns.promises.resolveCname/resolve4"`.
The `run.app` service number is environment-specific — it appeared in the original capture
(`research/01`) and is worth re-reading from a live network log rather than hard-coding.

**Gotcha:** `admin-api.juicemind.com` and `code-runner-graphics.juicemind.com` resolved to the
same A record (`192.178.128.121`) at capture time. That is a shared Google LB, **not** proof that
they run the same service. Do not use IP identity to conclude two services are the same.

---

## 2. The four processes that matter

```
  browser (play.juicemind.com)
      │  Authorization: Bearer <Firebase ID token>
      ├──► play.juicemind.com/api/*        app shell, profile, settings, analytics
      ├──► ide.juicemind.com/trpc/*         files, collab docs, run tickets
      ├──► classes.juicemind.com/trpc/*     classes
      ├──► admin-api.juicemind.com/trpc/*   site settings, watchlist
      │
      │  1) POST /trpc/codeRun.mintTicket  {ideId} → {ticket}
      ▼
  wss://code-runner[-graphics].juicemind.com/?…&ticket=…
      │   ticket in the query string, 60 s TTL, reusable within its project
      │   EVERY connection allocates its OWN container
      ▼
  bwrap sandbox  →  /root/JuiceMind/project  ← bind-mounted from the host project store
```

**Verified (2026-12-08):** the frontend opens exactly this URL when *Run code* is pressed —

```
wss://code-runner-graphics.juicemind.com/?language=python&filename=main.py
  &projectId=<MANGLED_ID>&maximizeWindows=true&enableGraphics=true&ticket=<JWT>
```

captured by patching `window.WebSocket` in the live page before clicking Run
(see `research/17` for the exact snippet). The same URL shape is produced by
`lib/juice.js:runnerUrl()`.

---

## 3. Identity model

| Identifier | Where it appears | Notes |
|---|---|---|
| `ideId` (UUID) | URL path `/sandbox/<ideId>`, all `ide.*` tRPC inputs | the sandbox project id |
| `mangledProjectId` | WS query `projectId`, `runconf.json`, host bind path | derived from `ideId`; see below |
| `userId` (Firebase uid) | `get.data.userId`, `getMe.id` | 28-char Firebase uid |
| `websiteId` | `get.data.websiteId` | public site id for the project |
| `ticket` | WS query only | 2-part base64url token, 60 s TTL |

**The mangled id is real and it matters.** The runner binds the project directory from the host
path `/mnt/teamsProjects/<mangled>/JuiceMind`:

```
--bind /mnt/teamsProjects/j6d0282b04a0-b0389-405b0-9a0c08-470118b08763d0/JuiceMind \
       /root/JuiceMind/project
```

**Verified:** that bwrap line was read out of `/proc/1/cmdline` inside a live container, and the
`mangled` value in it is byte-identical to the `p` field of the `mintTicket` ticket payload.

The mangling algorithm itself is **unknown**. Two samples:

| `ideId` | `mangledProjectId` |
|---|---|
| `6d282b4a-b389-405b-9ac8-470118b8763d` | `j6d0282b04a0-b0389-405b0-9a0c08-470118b08763d0` |
| `bf0e20a5-3dd4-4f12-889b-0a4ef857738a` | `jb0f00e020a05-3d0d04-4f012-889b0-0a04e0f0857738a0` |

It looks like a `0` is inserted between some hex characters and a `j` is prefixed, but the
insertion rule does not fall out of a simple per-character transform — the two samples do not
agree on a fixed period. **Do not implement it.** The server hands you the mangled id inside the
ticket, and — see the gotcha below — you can also just pass the raw `ideId`.

**Biggest gotcha in the whole codebase (verified 2026-12-08): the runner accepts the raw
`ideId` in the WS `projectId` parameter.** Connecting with `projectId=<ideId>` produced the exact
same result as `projectId=<mangled>`, and the container that came up had the correct
`--bind /mnt/teamsProjects/<mangled>/…` line — i.e. the server maps it for you. The earlier
notes in this repo that say "you must pass `--mangled`" are wrong; `lib/juice.js` keeps the
parameter but it is optional.

---

## 4. Data model

```
project (ide)
├── id, userId, websiteId, type (pythonvm | pythonturtle | …), chosenProjectLanguageByUser
├── entryPointFilePath, itemType, name, hasInitialized
├── fileSystem[]   ← fileOperations.fetchFileSystem  {type,name,isSynced,version,updatedAt}
│     └── file content lives in TWO places:
│           • filestore  — what the container sees at /root/JuiceMind/project
│           • collab doc — a CodeMirror 6 document, {doc, comments[], selection{}}
│           fileOperations.getFile reads the DOC (not the filestore)
│           collab.getState / collab.ensureState read the DOC
│           collab.applyTransforms writes the DOC; the filestore picks the change up
│           asynchronously (~1 s) and the container then sees it
│           filestoreSync.checkForNewerEditsInFilestore flags filestore-newer divergence;
│           filestoreSync.acceptFilestoreChanges PULLS the filestore copy into the DOC
└── runs            — not an entity. A run is a WS connection + a container.
```

**Verified (2026-12-08):** the two stores were made to disagree deliberately — upload `AAAA\n`,
`collab.ensureState` (doc v1 = `AAAA\n`), then upload `ZZZZZZ\n` over the same name. The upload
touches only the filestore, and `fileOperations.getFile` still returned `AAAA\n` v1 while
`filestoreSync.checkForNewerEditsInFilestore` returned **`true`**. Only
`acceptFilestoreChanges` moved the doc to `ZZZZZZ\n` — it is the *pull* direction.

**Verified:** a `collab.applyTransforms` write alone reaches the container. Before/after md5 of
the file inside a live container: 5 bytes `AAAA` (`ae5b468c…`) → 9 bytes `BBBBBBBB`
(`3146ccde…`); in a *running* container the same file read back `BEFORE=AAAA` → `AFTER=BBBBBBBB`
within ~8 s, with no `acceptFilestoreChanges` involved (see `research/23`).

> **Correction to earlier notes in this repo** (and to a claim made in the task brief):
> `fileOperations.getFile` reads the **collab doc**, not the filestore — and a change that
> lands only in the doc **does** change what runs.

---

## 5. The container, in one line

**Verified** from `/proc/1/cmdline` inside a live graphics container:

```
bwrap --unshare-all --new-session --die-with-parent
      --tmpfs /tmp --tmpfs /var --proc /proc
      --uid 1000 --gid 1000                      # user "JuiceMind"
      --setenv HOME /root --setenv DISPLAY :1
      --ro-bind /root/.fluxbox/init  /root/.fluxbox/init     # READ-ONLY
      --ro-bind /root/.fluxbox/apps-maximized /root/.fluxbox/apps   # READ-ONLY
      --ro-bind /app/.vnc/xstartup /opt/xstartup             # READ-ONLY
      --ro-bind /app/subrunner/dist /root/runner
      --bind /mnt/teamsProjects/<mangled>/JuiceMind /root/JuiceMind/project
      --bind /unixdir/<runHash> /unixdir/<runHash>
      --setenv JM_MESSAGING_SOCKET /unixdir/<runHash>/messaging.sock
      --setenv JM_BROKER_SOCKET   /unixdir/<runHash>/messaging.sock
      --ro-bind /tmp/runconf_<runHash>.json /tmp/runconf.json
      --chdir /root/JuiceMind/project
      /bin/bash -c '<setup>' ; node /root/runner/subrunner.cjs
```

`NoNewPrivs: 1`, `Seccomp: 2`, `CapEff: 0000000000000000`, no DNS, no egress.
Full breakdown in `research/16` and `research/17`.

---

## 6. The five end-to-end flows

### 6.1 Auth
`signInWithPassword` → ID token → `session.createCookie` → `__session` cookie → all later calls
carry `Authorization: Bearer <ID token>`.
Detail: `research/14-auth-flow.md`.

### 6.2 Page bootstrap
`getMe`+`settings.get` → `session.createCookie` → `siteSettings.get` → `sessionWatchlist.checkWatchlist`
→ `get`+`fileOperations.fetchFileSystem` (batched) → `collab.ensureState` → `filestoreSync.*`.
Detail: `research/15-api-surface.md` and `research/17-frontend-ide.md`.

### 6.3 Run
`codeRun.mintTicket {ideId}` → ticket → open WS → `TERMINAL_RESIZE` → read `TERMINAL_MESSAGE`.
Detail: `research/16-runner-protocol.md`.

### 6.4 Read a file
`fileOperations.fetchFileSystem` (names/versions) → `fileOperations.getFile` (content — the
**collab doc**, not the file on disk).
Detail: `research/22-fileio.md`.

### 6.5 Write a file
`collab.ensureState` (create the doc) → `collab.getState` (version + current length) →
`collab.applyTransforms` (whole-document splice `[[len, ...lines]]`) → the filestore syncs
within ~1 s and the container sees the new bytes. `filestoreSync.acceptFilestoreChanges` is
**not** part of this flow — it is the pull direction and would overwrite the new content.
Detail: `research/23-fileio-write.md`.

---

## 7. What is *not* here

- **No `codeRun.run` procedure.** Verified 2026-12-08: `POST /trpc/codeRun.run` returns
  `404 No procedure found on path "codeRun.run"`. The WS is the only execution path we have found.
- **No batch/headless run route.** `research/05` speculated a `batchMode` tRPC route might exist;
  it does not appear in the route table. Batch mode exists inside the runner (`runconf.json` has
  `executionMode`), but nothing public submits it.
- **No container reuse.** Every WS connection gets a fresh container (`research/18`).
- **No cross-connection state.** `/tmp`, processes, and the X server do not survive. The *project
  directory* does, because it is a host bind mount (`research/22`).

---

## 8. Reproduce the whole map

```bash
# 1. DNS
node -e "require('dns').promises.resolveCname('code-runner.juicemind.com').then(console.log)"

# 2. tRPC route census (which procedure names exist / 404)
JUICEMIND_TOKEN=<Firebase ID token> node -e "
const f=require('node-fetch');
f('https://ide.juicemind.com/trpc/codeRun.run?batch=1',{method:'POST',
  headers:{'content-type':'application/json',Authorization:'Bearer '+process.env.JUICEMIND_TOKEN},
  body:JSON.stringify({0:{}})}).then(r=>r.text()).then(console.log)"
# → 404 {"error":{"message":"No procedure found on path \"codeRun.run\"","code":-32004,…}}

# 3. mint a ticket and look inside it (2-part base64url, header is plain JSON)
JUICEMIND_TOKEN=… node -e "
const j=await(await fetch('https://ide.juicemind.com/trpc/codeRun.mintTicket?batch=1',{method:'POST',
  headers:{'content-type':'application/json',Authorization:'Bearer '+process.env.JUICEMIND_TOKEN},
  body:JSON.stringify({0:{ideId:'<ideId>'}})}).then(r=>r.json());
console.log(JSON.parse(Buffer.from(j[0].result.data.ticket.split('.')[0].replace(/-/g,'+').replace(/_/g,'/'),'base64')));"
# → { p: '<mangled>', d: '<ideId>', exp: <epoch> }
```

---

## 9. Cross-links

| Document | Covers |
|---|---|
| `research/14-auth-flow.md` | Firebase sign-in, token shape, session cookie, storage |
| `research/15-api-surface.md` | every tRPC route per host, request/response JSON, error shapes |
| `research/16-runner-protocol.md` | WS handshake, frame types, runconf, container lifecycle |
| `research/17-frontend-ide.md` | Next.js app structure, bootstrap sequence, DOM, storage, browser hooks |
| `research/18-concurrent-vms.md` | how many containers one account can hold at once |
| `research/19-fleet-ram.md` | per-VM resources and fleet RAM maths |
| `research/20-fleet-deepdive.md` | backing-node identification, boot_id sharding |
| `research/21-sharding.md` | is the limit per-project, per-user, or per-IP |
| `research/22-fileio.md` | file listing, reading, creating, moving, deleting |
| `research/23-fileio-write.md` | programmatic file content writes |
| `research/03-ws-protocol.md`, `research/05-subrunner.md` | early captures, language matrix, runner internals |
