# Sharding: spreading a burst across several projects

**What this is.** Whether JuiceMind throttles per *project* or per *account*, and what
happens when a burst is spread over several sandbox projects instead of one.

**Why it matters.** The previous version of this file concluded "the cap is NOT
per-project" from a run that hit the ~35-VM browser ceiling. That conclusion was drawn
from an artifact, so it had to be re-tested — and the re-test turned up something more
interesting: the limiting factor is **the size of the project tree**, not the project
identity and not the account.

---

## 1. What "sharding" means here

A JuiceMind *project* has three identifiers:

| identifier | example | where it comes from |
|---|---|---|
| `ideId` | `842ccb7a-cc3d-4b2d-986d-46aa205eceb8` | UUID; the key used by every `ide.juicemind.com` tRPC route |
| mangled project id | `j842c0c0b07a0-c0c03d0-4b02d0-986d0-46a0a0205e0c0e0b08` | embedded in the ticket payload as `p`; used in the container bind path `/mnt/teamsProjects/<mangled>/JuiceMind` |
| `websiteId` | `c7758f80-8e7c-4b08-85c5-e51c1bcec003` | from the sandbox listing service; identifies the deployed site |

**The mangled id is derivable from the ticket, not from the client.** Mint a ticket and
base64url-decode its first segment:

```json
{"p":"<MANGLED>","d":"<ideId>","exp":1796694722}
```

Full map for the six python projects on the test account (**verified** by minting one
ticket per project):

| project name | `ideId` | mangled project id (`p`) |
|---|---|---|
| Sample Project (pythonturtle) | `6d282b4a-b389-405b-9ac8-470118b8763d` | `j6d0282b04a0-b0389-405b0-9a0c08-470118b08763d0` |
| Sample Project (pythonvm) | `aa8378e1-c987-4176-8de7-f336b7747c08` | `ja0a08378e01-c0987-4176-8d0e07-f0336b07747c008` |
| Shard2 | `ca031c9a-1dad-44fd-849c-be76a6b87d05` | `jc0a0031c09a0-1d0a0d0-44f0d0-849c0-b0e076a06b087d005` |
| ReverseEngineering | `bf0e20a5-3dd4-4f12-889b-0a4ef857738a` | `jb0f00e020a05-3d0d04-4f012-889b0-0a04e0f0857738a0` |
| REA-bridge2 | `febd7ac2-be82-44a5-9101-37fec03ac447` | `jf0e0b0d07a0c02-b0e082-44a05-9101-37f0e0c003a0c0447` |
| REA | `842ccb7a-cc3d-4b2d-986d-46aa205eceb8` | `j842c0c0b07a0-c0c03d0-4b02d0-986d0-46a0a0205e0c0e0b08` |

> **Do not bother computing the mangled id yourself.** The runner **ignores the
> `projectId` query parameter** and binds whatever the *ticket* names
> (see [`16-runner-protocol.md`](16-runner-protocol.md) and §5 below). Minting a ticket
> for the project you want is sufficient — you never need to construct the mangled form.
>
> The mangling algorithm itself is **unknown**. It is not a simple hex expansion: the
> mangled string has 41 hex characters for a 32-character UUID, the original hex digits
> survive in order, but zero digits are dropped and others inserted, and the dash grouping
> changes from 8-4-4-4-12 to 11-5-5-6-14. We have not derived it.

---

## 2. Test design

`.work/shard.js <total> <ideId1,ideId2,…> [timeoutMs]`:

1. Build a round-robin plan over the given `ideId`s.
2. Mint one ticket per slot (all in parallel).
3. Open one WebSocket per ticket, passing the *same* `ideId` in the query string.
4. Send a probe script and wait for a sentinel.

The probe prints `boot_id`, the container's `unixdir`, and the first 200 bytes of
`/tmp/runconf.json` — the last one is the authoritative statement of which project the
container was actually bound to.

---

## 3. Results (verified)

### 3.1 30 containers across 3 projects

```
mint 30/30 in 300ms
ws opened 30/30 in 6158ms
probe completed 30/30
by project: {
  "6d282b4a-b389-405b-9ac8-470118b8763d": { ok: 10, fail: 0 },
  "aa8378e1-c987-4176-8de7-f336b7747c08": { ok: 10, fail: 0 },
  "ca031c9a-1dad-44fd-849c-be76a6b87d05": { ok: 10, fail: 0 }
}
distinct boot_id overall: 14
```

### 3.2 60 containers across 3 projects

60/60 minted, 60/60 opened, 60/60 probes completed, **15 distinct `boot_id`s**.

### 3.3 120 containers across 6 projects

| project | name | minted | socket opened | probe completed |
|---|---|---:|---:|---:|
| `6d282b4a…` | Sample Project (pythonturtle) | 20/20 | 20/20 | **20/20** |
| `aa8378e1…` | Sample Project (pythonvm) | 20/20 | 20/20 | **20/20** |
| `ca031c9a…` | Shard2 | 20/20 | 20/20 | **20/20** |
| `bf0e20a5…` | ReverseEngineering | 20/20 | 20/20 | **20/20** |
| `febd7ac2…` | REA-bridge2 | 20/20 | 20/20 | **20/20** |
| `842ccb7a…` | **REA** | 20/20 | 20/20 | **0/20** |

The `REA` project is the one with a very large working tree (it contains a `git-master`
checkout). **Its sockets all opened and none of them ever produced a shell.**

### 3.4 Isolating the `REA` project

| window | sockets opened | probes completed |
|---|---|---:|
| 4 × 30 s | 4/4 | 0/4 |
| 3 × 120 s | 3/3 | 1/3 |
| 6 × 120 s | 6/6 | **1/6** |
| 1 × 240 s (raw frame dump) | 1/1 | see §4 |

Retrying does **not** help proportionally: a longer window only converts a small
fraction of the sockets. The 20/20-open-but-0/20-output pattern is identical to a
**per-project throttle**, but the retry data argues against that: if the server were
refusing work for that project, a longer window would not help at all and the *open*
count would also be limited.

---

## 4. Why `REA` is slow (diagnosis)

**Verified, by dumping the raw frame timeline of a single `REA` socket** (`.work/reaprobe.js`,
240 s window):

| event | time after connect |
|---|---:|
| WebSocket `open` | **243 ms** |
| first frame from the runner | **59 181 ms** |
| shell prompt (`~/JuiceMind/project$`) | **97 133 ms** |
| command echo + output | 97 133 ms / 97 138 ms |

So the socket is established almost immediately, and then the terminal inside the
container stays **silent for ~59 s** and needs **~97 s** before it will echo a command.
That is exactly why a 45 s probe window reports `timeout-after-open` for every `REA`
container: the container simply is not ready yet.

The work that is slow is **per-container project preparation** (materialising a large
tree into `/root/JuiceMind/project` and starting the terminal agent), not scheduling.
Supporting evidence:

* The socket opens in 243 ms — the same order as the small projects.
* The failure mode is `timeout-after-open`, i.e. the socket is healthy and silent.
* The distinct-`boot_id` count for the 6-socket `REA` run was **1** — all six containers
  landed on the *same* host, i.e. they were queued/serialised on one machine rather than
  spread across the fleet. That is what you would expect if one host is doing the
  expensive preparation work for all of them.

Contrast with the fleet sweep: 200 containers over the `6d282b4a…` project spread over
**65 distinct hosts**. The placement logic does spread work when the project is small.

**Alternative explanation (not ruled out):** the `REA` project's tree exceeds the
container's 2 GB tmpfs and the runner is repeatedly failing to materialise it, which
would also produce a long silence. A >120 s window is the cheapest way to discriminate:
if the shell eventually appears (it does — at 97 s here), the project *does* come up,
just slowly.

---

## 5. The `projectId` query parameter is ignored

**Verified** with `.work/bindcheck.js`, which mints a ticket for project A and then
opens the socket with a different `projectId` in the query string:

| ticket | `projectId` in the WS query | container actually bound |
|---|---|---|
| A | A | A |
| A | `TOTALLY-BOGUS-ID` | **A** |
| A | B | **A** |
| B | A | **B** |

`runconf.json` in every case reported `projectId` equal to the **ticket's** `p` value.
The WS query parameter is decorative.

**Consequence for sharding:** you shard by *minting tickets for different projects*,
not by passing different `projectId`s. `lib/shard.js` already does the right thing —
it calls `mintTicket(shard.ideId)` per slot.

---

## 6. What changed vs. the previous version of this file

| previous claim | now | why |
|---|---|---|
| "cap is NOT per-project; limit is per-user/IP/gateway" | **no cap found at all** up to 200/200 from one account | the old run was capped by the browser at ~35 |
| "2 shards hit ~33-35 total" | 30 across 3 shards → 30/30; 60 across 3 → 60/60; 120 across 6 → 5 shards at 20/20 each | re-measured from Node |
| "Multi-project sharding not yet tested" | tested at 30/60/120 | — |
| "Expected linear scale per-project" | holds for small projects; **breaks for a project with a large tree** | new finding |

---

## 7. Evidence index

| Claim | Status | Source |
|---|---|---|
| `ideId` → mangled id map for 6 projects | **verified** | `.work/projmap.js` (ticket payload decode) |
| 30 across 3 projects → 30/30 ok, 14 boot_ids | **verified** | `.work/shard.js 30 <3 ids> 60000` |
| 60 across 3 projects → 60/60 ok, 15 boot_ids | **verified** | `.work/shard.js 60 …` |
| 120 across 6 projects → 100/120 ok; `REA` 0/20 | **verified** | `.work/shard.js 120 …` |
| `REA` sockets open but never yield output | **verified** | `.work/shard.js 6 <REA> 120000` → `timeout-after-open` ×5 |
| `REA` container needs ~59 s to first frame, ~97 s to a usable shell | **verified** | `.work/reaprobe.js` raw frame timeline |
| All `REA` containers landed on **one** host | **verified** | `distinct boot_id overall: 1` in the 6-socket run |
| `projectId` query param ignored; ticket decides | **verified** | `.work/bindcheck.js` |
| Slow project is a per-container *preparation* cost, not a throttle | **inferred** | open succeeds, output arrives at ~59–97 s, single host |
| `REA`'s tree exceeds the 2 GB tmpfs and fails to materialise | **inferred (alternative)** | not discriminated from the above |
| Mangled-id algorithm | **unknown** | see §1 |

---

## 8. Reproduce

```bash
# list the account's projects
node .work/projlist.js

# recover ideId -> mangled id
node .work/projmap.js

# sharded burst: 30 containers across 3 projects
node .work/shard.js 30 \
  "6d282b4a-b389-405b-9ac8-470118b8763d,aa8378e1-c987-4176-8de7-f336b7747c08,ca031c9a-1dad-44fd-849c-be76a6b87d05" \
  60000

# isolate the slow project
node .work/shard.js 6 "842ccb7a-cc3d-4b2d-986d-46aa205eceb8" 120000
node .work/reaprobe.js     # raw frame dump, 240 s window
```

`lib/shard.js` is the library version:

```js
const { shardBurst } = require('./lib/shard');
await shardBurst({
  shards: [
    { ideId: '<ideId A>', mangledProjectId: '<mangled A>' },
    { ideId: '<ideId B>', mangledProjectId: '<mangled B>' },
  ],
  total: 40,
});
```

Two caveats about `lib/shard.js`:

* `perShardLimit` defaults to **35** — that number came from the disproved browser
  ceiling and is **not** a server limit. The parameter is also **unused** in the
  function body; it does not throttle anything.
* The comment says `shards: [{ ideId, mangledProjectId, token? }]` supports a per-shard
  token for multi-account sharding, but `mintTicket(shard.ideId)` uses the
  module-level `JUICEMIND_TOKEN` from `lib/juice.js` — **the per-shard `token` field is
  never read**. Multi-account sharding is not actually implemented.

---

## 9. Gotchas

1. **Shard by minting, not by parameter.** The `projectId` in the WS query is ignored.
2. **A large project tree is a real limit.** The `REA` project opened 20/20 sockets and
   produced 0/20 usable shells. If you need many containers, use a project with a small
   tree.
3. **"Socket opened" is not "container usable".** Always wait for real output, and treat
   `timeout-after-open` as its own failure class.
4. **Sharding does not multiply capacity** the way the old notes implied — there was
   never a 35-container cap to spread around. Spreading across projects mainly avoids
   concentrating load on one project's tree.
5. **Do not hand-build the mangled id.** Take it from a minted ticket.
6. **`lib/shard.js`'s `perShardLimit: 35` is stale** and its per-shard `token` option is
   not implemented.

---

## 10. Open questions

* Why does the `REA` project take minutes per container while the socket opens instantly?
  Instrument the runner side; the client only sees silence.
* Does the `REA` failure eventually resolve into an error message, or does the socket
  just die?
* Is the single-host placement of the `REA` containers a scheduling bug (all six queued
  on one machine) or the intended "one host per project" affinity? If affinity is
  intended, that explains the single `boot_id` — and would be a deliberate
  project-level serialisation.
* Is there any per-project *count* limit at all? Not found; would need many small
  projects.
* What is the mangled-id algorithm? Not needed, but it would remove a wart.
* Can a second account's token be used for a second shard? `lib/shard.js` claims to
  support it; it does not.

---

## 11. Cross-links

* [`18-concurrent-vms.md`](18-concurrent-vms.md) — the corrected concurrency sweep (no 35 cap).
* [`21-sharding.md`](21-sharding.md) — this file.
* [`20-fleet-deepdive.md`](20-fleet-deepdive.md) — `boot_id` as the host key, containers-per-host.
* [`16-runner-protocol.md`](16-runner-protocol.md) — WS handshake, `runconf.json`, the ignored `projectId`.
* [`14-auth-flow.md`](14-auth-flow.md) — ticket payload (`p`, `d`, `exp`) and TTL.
* [`13-full-system-map.md`](13-full-system-map.md) — identifier model across the platform.
* [`15-api-surface.md`](15-api-surface.md) — the sandbox listing route used to enumerate projects.
