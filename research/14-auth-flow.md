# 14 — Auth flow

**What this is:** how a human types an email and password into `play.juicemind.com` and ends up
with a token that every JuiceMind API accepts.

**Why it matters:** every other API in this repo needs `Authorization: Bearer <something>`.
Getting that something — and knowing how long it lives and where it is stored — is the first
thing you have to solve before any other document is reproducible.

All claims are **verified** (we ran it and saw the result) unless marked **inferred**.
Captured live 2026-12-08 against our own account.

---

## 1. The identity provider is stock Firebase

Project id: `juicemind-a9d9e` (**verified** — it appears in the ID-token `iss`/`aud` and in the
IndexedDB key name).

| Endpoint | Method | Purpose |
|---|---|---|
| `https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key=<API_KEY>` | POST | email+password → idToken + refreshToken |
| `https://identitytoolkit.googleapis.com/v1/accounts:lookup?key=<API_KEY>` | POST | idToken → account record |
| `https://securetoken.googleapis.com/v1/token?key=<API_KEY>` | POST | refreshToken → fresh idToken |
| `https://firebaseinstallations.googleapis.com/…` | POST | install id (FIS) |
| `https://firebaseremoteconfig.googleapis.com/…` | POST | remote config |

**Verified** — the browser really does call `identitytoolkit/v1/accounts:lookup` on page load
(captured in the DevTools network log of the live IDE page).

### Finding the API key

The key is a **public client key** shipped in the frontend bundle. Do not treat it as a secret,
but do not commit it either — it is still a credential identifier.

**Verified** method (no scraping of secrets, just a grep of public JS):

```bash
# 1. get the chunk list from the sandbox page
node -e "
const f=require('node-fetch');
const t=require('./.work/token.json');
(async()=>{
  const html=await (await f('https://play.juicemind.com/sandbox/'+t.ideId,
    {headers:{Authorization:'Bearer '+t.token}})).text();
  const chunks=[...new Set(html.match(/\/_next\/static\/chunks\/[a-zA-Z0-9_\-.]+\.js/g)||[])];
  for(const c of chunks){
    const js=await (await f('https://play.juicemind.com'+c)).text();
    if(/juicemind-a9d9e/.test(js)){
      const m=js.match(/apiKey[\"'\s:]+\"(AIza[A-Za-z0-9_\-]+)\"/);
      console.log(c, m?'<API_KEY found>':'no apiKey literal');
    }
  }
})();"
```

On 2026-12-08 the Firebase chunk was `/_next/static/chunks/3oobx9umse65_.js` (≈519 KB) and
contained both `apiKey` and `juicemind-a9d9e`. Chunk names change on every deploy — resolve it
at runtime, never hard-code it.

---

## 2. Sign-in

**Verified** — the endpoint contract (called with deliberately bogus credentials so nothing
real was used):

```
POST https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key=<API_KEY>
Content-Type: application/json

{"email":"<EMAIL>","password":"<PASSWORD>","returnSecureToken":true}
```

Response on failure — **verified**:

```json
{
  "error": {
    "code": 400,
    "message": "EMAIL_NOT_FOUND",
    "errors": [{"message": "EMAIL_NOT_FOUND", "domain": "global", "reason": "invalid"}]
  }
}
```

On success (shape per the Firebase REST contract, **inferred** from the platform's own JS SDK
usage — we did not have a valid password to test with):

```json
{
  "idToken": "<JWT>",
  "refreshToken": "<OPAQUE>",
  "expiresIn": "3600",
  "localId": "<UID>"
}
```

### Account lookup

**Verified** (bogus token):

```
POST https://identitytoolkit.googleapis.com/v1/accounts:lookup?key=<API_KEY>
{"idToken":"not-a-token"}
→ 400 {"error":{"code":400,"message":"INVALID_ID_TOKEN",…}}
```

### Refresh

**Verified** (bogus refresh token):

```
POST https://securetoken.googleapis.com/v1/token?key=<API_KEY>
Content-Type: application/json

{"grant_type":"refresh_token","refresh_token":"<OPAQUE>"}
→ 400 {"error":{"code":400,"message":"INVALID_REFRESH_TOKEN","status":"INVALID_ARGUMENT"}}
```

On success it returns a new `idToken` (and often a rotated `refreshToken`).

---

## 3. What the ID token actually contains

**Verified** by base64url-decoding the payload of a live token:

```json
{
  "iss": "https://securetoken.google.com/juicemind-a9d9e",
  "aud": "juicemind-a9d9e",
  "sub": "<UID>",
  "iat": 1796687434,
  "exp": 1796691034,
  "auth_time": 1796687434,
  "email": "<EMAIL>",
  "email_verified": true,
  "firebase": {
    "identities": {"email": ["<EMAIL>"]},
    "sign_in_provider": "password"
  }
}
```

| Claim | Status |
|---|---|
| `iss` = `https://securetoken.google.com/juicemind-a9d9e` | **verified** |
| `aud` = `juicemind-a9d9e` | **verified** |
| `sub` == the `userId` returned by `getMe.id` | **verified** (same value) |
| token lifetime 3600 s | **verified** (`exp - iat == 3600` on the live token) |
| header `kid` `81805e76fd5fa2fd91cbb39e4b7ef05469bddce` | **verified** — Firebase signing key id |

Note: the token is **not** the same as the `__session` cookie. See §5.

---

## 4. How the app turns a token into a session

**Verified** request (captured from the DevTools network log of the live page):

```
POST https://play.juicemind.com/api/auth/trpc/session.createCookie,session.createCookie?batch=1
Authorization: Bearer <ID token>
Content-Type: application/json
x-requested-with: XMLHttpRequest
Origin: https://play.juicemind.com

{"0":{"idToken":"<JWT>"},"1":{"idToken":"<JWT>"}}
```

Response:

```json
[{"result":{"data":{"success":true,"userId":"<UID>"}}},
 {"result":{"data":{"success":true,"userId":"<UID>"}}}]
```

Response headers include:

```
set-cookie: __session=<JWT>; Max-Age=432000; Path=/; HttpOnly; Secure; SameSite=Lax
vary: trpc-accept, accept, Origin, Accept-Encoding
access-control-allow-origin: https://play.juicemind.com
x-request-id: <UUID>
```

**Correction to earlier notes in this repo:** the `__session` cookie lives **5 days**
(`Max-Age=432000`), not 14. The `__session` value is a *Firebase session cookie* JWT:

```json
{
  "iss": "https://session.firebaseapp.com/juicemind-a9d9e",
  "aud": "juicemind-a9d9e",
  "sub": "<UID>",
  "user_id": "<UID>",
  "auth_time": 1796687434,
  "iat": 1796690666,
  "exp": 1797122666,
  "email": "<EMAIL>",
  "email_verified": true,
  "firebase": {...}
}
```

**Verified** (`exp - iat == 432000`).

**The single-procedure form works too** and behaves identically:

```
POST https://play.juicemind.com/api/auth/trpc/session.createCookie?batch=1
{"0":{"idToken":"<JWT>"}}
→ [{"result":{"data":{"success":true,"userId":"<UID>"}}}]
```

`idToken` is **required** — omitting it gives
`400 BAD_REQUEST` with a Zod issue at path `["idToken"]` (**verified**).

### `registerOrLoginUser`

**Verified** — the endpoint exists but requires more fields than the old notes suggested:

```
POST https://play.juicemind.com/api/auth/trpc/registerOrLoginUser?batch=1
```

400 response body names three required fields (**verified**):

| Field | Type | Notes |
|---|---|---|
| `authMethod` | `'email' \| 'google'` | literal union |
| `email` | string | |
| `isSignup` | boolean | |

The full happy-path body was **not** captured — we only have the validation errors. To discover
it, hook `fetch` in the page during a fresh sign-up (see `research/17` for the hook pattern).

---

## 5. Where each credential lives in the browser

**Verified** by reading the live page's storage:

| Store | Key | Contents |
|---|---|---|
| IndexedDB `firebaseLocalStorageDb` → store `firebaseLocalStorage` | `firebase:authUser:<API_KEY>:[DEFAULT]` | the Firebase user record incl. `refreshToken` |
| IndexedDB | `firebase-heartbeat-database`, `firebase-installations-database`, `firebase_remote_config` | Firebase internals |
| cookie | `__session` | Firebase session JWT, HttpOnly, Secure, SameSite=Lax, Max-Age 432000 |
| cookie | `_ga`, `_ga_WF6EMLKD4V`, `TawkConnectionTime`, `twk_uuid_<id>` | analytics / chat widget |
| `localStorage` | `twk_token_<id>`, `twk_<id>`, `anonymousUserId`, `supportChatDisabledForStudents` | third-party chat + anon id |
| memory | the `Authorization: Bearer` value | the ID token the tRPC client attaches to each request |

**Verified** — the ID token is *not* read from `localStorage` by our scripts; it is read from the
IndexedDB `firebaseLocalStorage` record and held in memory by the Firebase SDK.

**Gotcha:** `document.cookie` does **not** expose `__session` (HttpOnly). You can see it in
DevTools → Application → Cookies, or in the request `Cookie` header.

---

## 6. What the API actually requires

**Verified** — every request below was made with only `Authorization: Bearer <ID token>`:

| Call | Works with only the ID token? |
|---|---|
| `ide.juicemind.com/trpc/*` | yes |
| `play.juicemind.com/api/users/trpc/*` | yes |
| `play.juicemind.com/api/auth/trpc/session.createCookie` | yes (the ID token is in the body) |
| `admin-api.juicemind.com/trpc/*` | yes |
| `classes.juicemind.com/trpc/*` | yes |
| `ide.juicemind.com/upload/file` | yes |
| `code-runner*.juicemind.com` WS | **no** — needs a `ticket` instead |

The WS host does **not** accept the ID token. It accepts the short-lived ticket minted by
`codeRun.mintTicket` (**verified** — the ticket is a 2-part token, not the Firebase JWT).

### Ticket shape

**Verified** by base64url-decoding the first segment of a live ticket:

```json
{"p":"<MANGLED_PROJECT_ID>","d":"<IDeId>","exp":1796690117}
```

| Field | Meaning |
|---|---|
| `p` | mangled project id — the value the runner uses for the host bind path |
| `d` | the raw `ideId` |
| `exp` | epoch seconds; `exp - now == 60` on every ticket we minted |

The second segment is a 43-char signature. The ticket has a **60 s TTL**
(**verified**: two tickets minted in the same second share an `exp`, and a ticket minted twice
for the same project produced the same `p`).

**The ticket is NOT single-use** — earlier notes in this repo said it was; that is wrong.
Re-using one ticket opened a second socket, and five concurrent sockets opened on a single
ticket, all successfully. It works at t+55 s and fails at t+70 s with WebSocket close
code **1008**. A bogus ticket, or a missing `ticket` parameter, also *opens* the socket and
then closes 1008 — the handshake is not where authorisation is enforced. See
[`18-concurrent-vms.md`](18-concurrent-vms.md) §4.

---

## 7. Reproduce

```bash
export JUICEMIND_TOKEN=<Firebase ID token>       # export; never commit
export JUICEMIND_IDE_ID=<sandbox uuid>

# sanity: call a read-only tRPC route
curl -s -H "Authorization: Bearer $JUICEMIND_TOKEN" \
  "https://ide.juicemind.com/trpc/fileOperations.fetchFileSystem?batch=1&input=%7B%220%22%3A%7B%22ideId%22%3A%22$JUICEMIND_IDE_ID%22%7D%7D"

# mint a ticket and decode it (no signature check needed)
curl -s -X POST -H "Authorization: Bearer $JUICEMIND_TOKEN" -H 'content-type: application/json' \
  -d "{\"0\":{\"ideId\":\"$JUICEMIND_IDE_ID\"}}" \
  "https://ide.juicemind.com/trpc/codeRun.mintTicket?batch=1"
```

`tools/upload_test.py` and `lib/juice.js` both read the token from the environment and never
write it to disk.

---

## 8. Gotchas

1. **Do not put the API key in a commit.** It is a public client key, but it identifies the
   project and belongs in your local env, not in git.
2. **`session.createCookie` returns `Set-Cookie` even when called from a script.** Reading it
   with `node-fetch` v2 requires `res.headers.raw()['set-cookie']` — `res.headers.getSetCookie()`
   does not exist on that client and silently yields `[]`. This cost an hour.
3. **The `__session` cookie is not the API credential.** Scripted calls use the `Authorization`
   header; the cookie exists for the browser's own navigation and for SSR.
4. **Token TTL is 1 hour; ticket TTL is 60 s.** A long-running automation must refresh the ID
   token (refresh token in IndexedDB) and re-mint the ticket per run.
5. **The `Bearer` header is also what the WS host rejects.** Do not try to pass the ID token in
   the WS query string.

---

## 9. Open questions

| Question | How to settle it |
|---|---|
| What is the happy-path body for `registerOrLoginUser`? | Hook `fetch` in the page during a fresh signup. |
| Does the platform ever mint a token with a non-password provider? (`google`) | Sign in with Google once and capture the `Authorization` header claims. |
| Is `__session` used by `ide.juicemind.com` at all? | Call `ide` tRPC with only the cookie and no `Authorization` header. |
| Exact refresh-token rotation policy | Mint, refresh, compare `refreshToken` before/after. |

---

## 10. Cross-links

- `research/13-full-system-map.md` — where these calls sit in the whole system
- `research/15-api-surface.md` — the full route table these tokens unlock
- `research/16-runner-protocol.md` — how the ticket is used on the WS
- `research/17-frontend-ide.md` — the browser-side auth/session bootstrap
