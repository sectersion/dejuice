# 17 — Frontend IDE

**What this is:** the `play.juicemind.com/sandbox/<ideId>` page — what it is built from, what it
calls on load, what it keeps in the browser, and how to instrument it from DevTools.

**Why it matters:** the page is the only place the frontend's own decisions are visible (the WS
URL it builds, the analytics events it sends, the collab document it edits). Everything we could
not find in the API surface we found here by reading the DOM and the network log.

**verified** = observed in the live page on 2026-12-08 (Chrome 158, Windows). **inferred** = deduced.

---

## 1. The app shell

| Property | Value | Status |
|---|---|---|
| URL | `https://play.juicemind.com/sandbox/<ideId>` | **verified** |
| `<title>` | `Sandbox - JuiceMind` | **verified** |
| Framework | Next.js **App Router** | **verified** — RSC payload, `_next/static/chunks/turbopack-*.js` |
| Bundler | Turbopack | **verified** — chunk `turbopack-077hmtqrhcoji.js` |
| SSR HTML size | ~20.9 KB | **verified** |
| Script tags in the SSR HTML | 41 | **verified** |
| Editor | **CodeMirror 6** (`.cm-editor`), one instance | **verified** — zero `.CodeMirror` (v5) nodes |
| Response headers on the HTML | `content-type: text/html; charset=utf-8`, `server: Google Frontend` | **verified** |

The page renders with only `Authorization: Bearer <ID token>` — no `__session` cookie required
for the SSR response (**verified**).

---

## 2. Theme tokens (verified via `getComputedStyle`)

```js
const cs = getComputedStyle(document.documentElement);
['--ide-editor-bg','--ide-surface','--ide-accent','--ide-border','--ide-text']
  .map(k => k + '=' + cs.getPropertyValue(k).trim());
```

| Variable | Value |
|---|---|
| `--ide-editor-bg` | `#00254b` |
| `--ide-surface` | `#001326` |
| `--ide-accent` | `#ff9d00` |
| `--ide-border` | `#384756` |
| `--ide-text` | `#ffffff` |

`document.documentElement.getAttribute('data-ide-theme')` → **`cobalt`** (**verified**; the
attribute is on `<html>`, not `<body>`).

The theme name comes from the server: `settings.get` returns
`editor: { ideTheme:"cobalt", ideFontSize:"14px", ideIndentSize:2, disableIdeWordWrap:true, vncAutoResize:false }`
(**verified**). Changing the theme server-side changes the page — the CSS vars are derived from
`ideTheme`.

---

## 3. Bootstrap network sequence (verified, DevTools network log)

Order captured on a fresh page load, in order:

| # | Method | URL | Notes |
|---|---|---|---|
| 1 | POST | `identitytoolkit.googleapis.com/v1/accounts:lookup?key=<API_KEY>` | Firebase refresh/validate |
| 2 | GET | `play.juicemind.com/api/users/trpc/getMe,settings.get?batch=1&input=%7B%7D` | batched |
| 3 | POST | `play.juicemind.com/api/auth/trpc/session.createCookie,session.createCookie?batch=1` | sets `__session` |
| 4 | GET | `play.juicemind.com/api/users/trpc/settings.get?batch=1&input=%7B%7D` | |
| 5 | GET | `admin-api.juicemind.com/trpc/sessionWatchlist.checkWatchlist?batch=1&input=%7B%7D` | |
| 6 | GET | `ide.juicemind.com/trpc/get,fileOperations.fetchFileSystem?batch=1&input={"0":{"projectId":…},"1":{"ideId":…}}` | batched, both routes in one call |
| 7 | GET | `play.juicemind.com/api/users/trpc/settings.get?batch=1&input=%7B%7D` | repeated |
| 8 | GET | `ide.juicemind.com/trpc/get,fileOperations.fetchFileSystem?batch=1&input=…` | repeated |
| 9 | POST | `ide.juicemind.com/trpc/collab.ensureState?batch=1` | body `{"0":{"ideId":…,"filepath":"main.py"}}` |
| 10 | GET | `ide.juicemind.com/trpc/filestoreSync.checkForNewerEditsInFilestore?batch=1&input={"0":{"ideId":…,"filepath":"main.py"}}` | |
| 11 | GET | `ide.juicemind.com/trpc/fileOperations.fetchFileSystem?batch=1&input=…` | **×4** — this is the polling loop |
| 12 | POST | `play.juicemind.com/api/users/trpc/app.sync` | `app_session` event |
| 13 | POST | `ide.juicemind.com/trpc/filestoreSync.acceptFilestoreChanges?batch=1` | body `{"0":{"ideId":…,"filepath":"main.py"}}` |

**`fetchFileSystem` is polled.** Four calls fired within a few seconds of load with no
user action. That is the dirty-check loop: `filestoreSync.checkForNewerEditsInFilestore` +
`fetchFileSystem` version comparison. If you write a file out-of-band you will see the UI
react within a second or two.

**`filestoreSync.acceptFilestoreChanges` was not in the earlier route list** — it only appears
once the editor has a doc and there are filestore edits to accept. Its response
(**verified**):

```json
{"success":true,"message":"Filestore changes accepted successfully",
 "metadata":{"originalContentLength":2734,"newContentLength":3836,"versionIncrement":1,"appliedVersion":7}}
```

---

## 4. UI map (verified, `aria-label` + button text)

```
Toggle file explorer | Run code / Stop code | Start debugger | Record Screen | Share | Enter fullscreen
└─ "IDE workspace"
   ├─ "Editor panel"
   │    ├─ tab "main.py"  ("Close main.py")
   │    └─ "Open editor tabs", "New tab", "Panel actions"
   │         └─ CodeMirror 6 surface  (.cm-editor)
   └─ "Resize vertical editor panels"
Console panel: "Console", "Close Console", "Terminal input"
Display panel: "Hide display", "Fixed size", "Program graphics output"
Status: "Synced"
```

**Gotcha:** the run button's label flips between **`Run code`** and **`Stop code`** while a
container is live. A script that clicks `aria-label="Run code"` will fail silently on the second
run — always re-query, or match `/Run code|Stop code/`.

Also present but observed only as aria-labels (no visible text): `Start debugger`,
`Record Screen`, `IDE workspace`, `Editor panel`, `Open editor tabs`, `Panel actions`, `Synced`,
`Resize vertical editor panels`, `Terminal input`, `Program graphics output`.

The graphics panel label `Hide display` / `Fixed size` maps to `settings.editor.vncAutoResize`.

---

## 5. Browser storage (verified)

### `localStorage`

```
twk_token_611b33fcd6e7610a49b085a8
twk_611b33fcd6e7610a49b085a8
anonymousUserId
supportChatDisabledForStudents
```

The `twk_*` keys are third-party (Tawk.to support chat) — not JuiceMind. `anonymousUserId` is
JuiceMind's.

### `document.cookie` (i.e. **not** HttpOnly)

```
_ga
_ga_WF6EMLKD4V
TawkConnectionTime
twk_uuid_611b33fcd6e7610a49b085a8
```

The `__session` cookie is **HttpOnly** and therefore invisible here — see `research/14`.

### IndexedDB

| Database | Store | Key | Contents |
|---|---|---|---|
| `firebaseLocalStorageDb` | `firebaseLocalStorage` | `firebase:authUser:<API_KEY>:[DEFAULT]` | the Firebase user record incl. `refreshToken` |
| `firebaseLocalStorage` | — | — | legacy/companion db |
| `firebase-heartbeat-database` | — | — | Firebase heartbeat |
| `firebase-installations-database` | — | — | install id (FIS) |
| `firebase_remote_config` | — | — | remote config cache |

```js
// read the auth record (no secrets printed unless you ask for them)
const db = await new Promise(r => { const q = indexedDB.open('firebaseLocalStorageDb'); q.onsuccess = () => r(q.result); });
const keys = await new Promise(r => { const q = db.transaction('firebaseLocalStorage','readonly').objectStore('firebaseLocalStorage').getAllKeys(); q.onsuccess = () => r(q.result); });
```

---

## 6. Instrumentation recipes (verified working)

### Capture the runner WS URL the app builds

```js
window.__ws = [];
const O = window.WebSocket;
window.WebSocket = function (u, p) { window.__ws.push(String(u)); return p !== undefined ? new O(u,p) : new O(u); };
window.WebSocket.prototype = O.prototype;
// click Run code, then:
window.__ws.map(u => u.replace(/ticket=[^&]+/, 'ticket=<JWT>'));
```

### Capture frames in both directions

```js
window.__frames = [];
const O = window.WebSocket;
function W(u, p) {
  const s = p !== undefined ? new O(u,p) : new O(u);
  const send = s.send.bind(s);
  s.send = d => { window.__frames.push({dir:'c->s', d: String(d).slice(0,200)}); return send(d); };
  s.addEventListener('message', e => {
    const raw = typeof e.data === 'string' ? e.data : '[binary]';
    let type = null; try { type = JSON.parse(raw).type; } catch {}
    window.__frames.push({dir:'s->c', type, d: raw.slice(0,200)});
  });
  return s;
}
W.prototype = O.prototype; Object.assign(W, O); window.WebSocket = W;
```

### Capture every fetch/XHR (mintTicket + app.sync + WS-adjacent calls)

```js
window.__reqs = [];
const of = window.fetch;
window.fetch = async (...a) => {
  const url = String(a[0]); window.__reqs.push({url, method: a[1]?.method || 'GET'});
  return of(...a);
};
```

---

## 7. Earlier observations not re-verified this session

Flagged so nobody mistakes them for fresh data:

| Claim | Source | Status |
|---|---|---|
| Per-project-type dynamic editor chunks (`ide`, `snap`, `scratch`, `gamelab`, `applab`, `ailab`, `earsketch`) | original `research/17` chunk map | **not re-verified** — chunk ids change on every deploy; re-derive by diffing the chunk list |
| Sentry `sample_rate: 0.1` | original `research/17` | **not re-verified** |
| MUI `CircularProgress` spinner during load | original `research/17` | **not observed** at capture time (0 nodes) — it is transient |
| Chunk ids `0ptgx4n_gn4cd.js` etc. | original `research/17` | **stale** — the 2026-12-08 chunk list is different |

Chunk names are build artefacts. Resolve them at runtime; never hard-code.

---

## 8. Gotchas

1. **The app calls `fetchFileSystem` on a timer.** Your own polling will double up; that is
   harmless but noisy in the network log.
2. **`Run code` becomes `Stop code`.** Re-query the button each time.
3. **The WS is opened before the file is even read.** The runner pulls the project server-side;
   the editor's content is not in the WS URL.
4. **`__session` is HttpOnly** — `document.cookie` will not show it, but the request `Cookie`
   header will.
5. **Chunk ids are per-deploy.** Anything that references a chunk id in a script will rot.
6. **`tawk_*` keys are not ours.** Do not treat them as session state.

---

## 9. Open questions

| Question | How to settle it |
|---|---|
| What editor type is selected per project `type`? | `ide.juicemind.com/trpc/get` returns `type` and `chosenProjectLanguageByUser`; map it against the loaded chunks |
| How does the editor talk to the collab service (Yjs/Firestore/gRPC-web)? | hook `WebSocket` + `fetch` + `XMLHttpRequest` **before** the page loads (`Page.addScriptToEvaluateOnNewDocument`) and open a file |
| Where does the `app.sync` `code_run` event fire, and what payload does it carry? | hook `fetch`, click Run, dump `__reqs` |
| Is there a keyboard shortcut for Run? | read the toolbar's `onKeyDown` via the chunk, or brute-force `keydown` events |
| Does the display panel use a separate WS from the terminal? | count sockets opened when toggling the display |

---

## 10. Cross-links

- `research/13-full-system-map.md` — the system this page sits in
- `research/14-auth-flow.md` — the token and `__session` this page uses
- `research/15-api-surface.md` — every route the page calls
- `research/16-runner-protocol.md` — the WS this page opens
- `research/22-fileio.md`, `research/23-fileio-write.md` — the file/collab routes this page drives
