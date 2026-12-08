# Concurrency: how many sandbox VMs can one account hold at once?

**What this is.** A measurement of how many JuiceMind sandbox containers a single
Firebase account can run *simultaneously* — mint tickets, open runner WebSockets, and
execute a command inside each container — plus how the number behaves as you scale up
and how long a ticket stays valid.

**Why it matters.** The previous version of this file concluded there was a hard cap of
"~35 concurrent VMs" per account and used it as the basis for the fleet-RAM maths in
[`19-fleet-ram.md`](19-fleet-ram.md). That number was an artifact of how the first probe
was run. This file records the corrected measurement: the cap is not ~35.

---

## 1. Method

All measurements below were produced by `.work/fleet.js` (scratch, gitignored), which:

1. `POST https://ide.juicemind.com/trpc/codeRun.mintTicket?batch=1` with
   `{"0":{"ideId":"<ideId>"}}` — one request per container, all fired in parallel.
2. Opens `wss://code-runner.juicemind.com/?language=shell_runner&filename=main.py&projectId=<ideId>&maximizeWindows=true&ticket=<ticket>`.
3. Sends `TERMINAL_RESIZE` then, 2 s later, `TERMINAL_DATA` containing a base64 blob that
   is decoded to a shell script printing `boot_id`, `MemTotal`, `nproc`, `hostname`,
   `unixdir`, CPU `model` and `kernel`.
4. Waits for a sentinel echoed at the end of the script, then records the wall-clock time
   from socket creation to `open` and from `open` to probe completion.

The same script was run against `code-runner-graphics.juicemind.com` with
`enableGraphics=true` (doc 20).

**Important property of the runner:** the WebSocket `projectId` query parameter is
**ignored**. The container that gets bound is decided by the *ticket*, not by the query
string (see [`16-runner-protocol.md`](16-runner-protocol.md) and
[`13-full-system-map.md`](13-full-system-map.md)). So every "shard" in this file is
really a different *ticket*, and multi-project sharding is only meaningful when the
ticket is minted for that project.

---

## 2. Measured results (verified)

All rows were run on 2026-12-07 from a single IP with a single Firebase bearer token and
a single `ideId`.

| N (parallel) | tickets minted | WS opened | command executed | wall-clock to 100 % open | open p50 | open p90 | open max |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 10 | 10/10 | 10/10 | 10/10 | ~1.5 s | — | — | — |
| 20 (graphics host) | 20/20 | 20/20 | 20/20 | 13.7 s | 355 ms | 1 393 ms | 3 814 ms |
| 40 | 40/40 | 40/40 | 40/40 | 2 431 ms | 257 ms | 290 ms | 357 ms |
| 120 | 120/120 | 120/120 | 120/120 | ~7 s | — | — | — |
| 200 | 200/200 | 200/200 | 200/200 | 11 917 ms | 3 568 ms | 6 029 ms | 8 651 ms |

Mint throughput (parallel `codeRun.mintTicket` calls, one account):

| N | tickets minted | wall-clock | rate |
|---:|---:|---:|---:|
| 40 | 40/40 | 409 ms | ~98/s |
| 200 | 200/200 | 1 371 ms | ~146/s |
| 200 (graphics run) | 20/20 | 505 ms | ~40/s |

**No failure was observed at any N.** Every socket that was opened also successfully
executed a command and returned its output. There was no HTTP 429, no close code 1008, no
`ws-error`, and no "opened but never produced output" case.

### 2.1 The "35 concurrent VMs" figure was a measurement bug

The original probe was run **inside one Chrome tab** and used a 10 s timeout. Chrome
caps concurrent WebSocket connections per host (the classic 255 limit, but with per-host
socket exhaustion and per-tab timers), so beyond ~35 in-flight sockets the *browser* gave
up, not the server. Reproducing the same N from Node (`ws` package) with no browser
gives 200/200.

The difference in failure signature confirms it: browser-side failures were
`ws-error`/`timeout with no output` (client never got a working socket), while
server-side throttling would show up as a WS handshake rejection or a `1008`/`1013`
close. We never saw either at any N up to 200.

> **Correction.** There is no per-account concurrency cap of ~35 that we could find.
> The effective ceiling is >200 concurrent containers from one account/IP.
> The upper bound is unknown; see §7.

---

## 3. Latency scaling

Open latency is essentially linear in N past ~40, consistent with the fleet absorbing
demand by starting more hosts rather than by queueing on existing ones:

| N | p50 open | p90 open | max open |
|---:|---:|---:|---:|
| 40 | 257 ms | 290 ms | 357 ms |
| 200 | 3 568 ms | 6 029 ms | 8 651 ms |

At N=40 the whole burst was open in under a quarter of a second per socket. At N=200 the
median socket took 3.5 s to open and the slowest 8.7 s. The *time to first command
output* adds a further ~2 s because the probe deliberately waits 2 s after `open` before
sending `TERMINAL_DATA`, plus shell startup.

**Practical consequence:** an interactive user opening one terminal sees sub-second
connects; a batch harness opening 200 sees seconds-scale queueing per socket but zero
errors.

---

## 4. Ticket lifetime (verified)

`codeRun.mintTicket` returns an opaque ticket. Behaviour measured with `.work/probe6.js`:

| scenario | result |
|---|---|
| same ticket, second socket, immediately after the first | **opens fine** |
| same ticket, 5 concurrent sockets | **all 5 open** |
| same ticket re-used after 20 s | **opens fine** |
| ticket minted at t, socket opened at t+55 s | **opens fine** |
| ticket minted at t, socket opened at t+70 s | WS opens, then **close code 1008** |
| bogus ticket (`not-a-ticket`) | WS opens, then **close code 1008** |
| `ticket` query parameter omitted entirely | WS opens, then **close code 1008** |

So:

* Tickets are **reusable**, not single-use. The original note in
  [`14-auth-flow.md`](14-auth-flow.md) saying "single use" is **wrong**.
* Ticket TTL is on the order of **60 s** (works at +55 s, fails at +70 s). Exact TTL is
  unknown — it could be 60 s or something between 56 s and 70 s.
* An invalid ticket is not rejected at the HTTP/WS handshake layer: the upgrade succeeds
  and the failure arrives as a WebSocket **close 1008 (policy violation)**, typically
  within a second. Any client must therefore treat "socket opened" as *not* proof of
  authorisation and must watch for the 1008 close.

---

## 5. Soak (verified)

`.work/soak.js`: 60 sockets opened against one project, held open, then probed at the
end of the window.

* 60/60 sockets opened.
* After a **180 s** hold, **59/60 were still alive**. The one that died closed
  **silently** (no error frame, no close code surfaced) — cause unknown, could be idle
  reaping on the runner side or a network blip.
* No memory-pressure symptom was visible at the client side.

This is a 3-minute soak only. It does **not** prove multi-hour stability.

---

## 6. Evidence index

| Claim | Status | How observed |
|---|---|---|
| 200 concurrent containers from one account all mint/open/execute | **verified** | `.work/fleet.js 200 60000` — `mint 200/200`, `ws opened 200/200`, `probe completed 200/200` |
| 40/40 success with p50 257 ms | **verified** | `.work/fleet.js 40 45000` |
| Mint rate ~146/s at N=200 | **verified** | 200 mints in 1 371 ms |
| Tickets are reusable | **verified** | `.work/probe6.js` cases 1, 2 |
| Ticket TTL ≈ 60 s | **verified** (bounded, not exact) | open at +55 s OK, +70 s → close 1008 |
| Bogus / missing ticket → close 1008 | **verified** | `.work/probe6.js` cases 3, 4 |
| The "~35" ceiling was a browser artifact | **verified** (by contrast) | same N reproduces from Node with 0 failures; failures in-browser were `ws-error` |
| Server has *no* cap at all | **inferred** | untested above 200; could be a much higher limit |
| Runner starts new hosts on demand rather than queueing | **inferred** | open latency grows linearly, boot_id count grows with N ([`20-fleet-deepdive.md`](20-fleet-deepdive.md)) |

---

## 7. Open questions

* **Is there a per-account or per-IP cap above 200?** Not found. To test, sweep
  N = 500 / 1000 from Node with `ws` and watch for close codes 1008/1013 or handshake
  failures. Needs a longer deadline per socket (the runner has to boot a container).
* **Is there a cap per project?** Untested at scale — see
  [`21-sharding.md`](21-sharding.md), where one large project was slow rather than
  throttled.
* **Is `codeRun.mintTicket` rate-limited?** 200 parallel mints succeeded with no 429 and
  no visible `Retry-After`. Response headers were not captured in detail; the raw
  response headers for a mint burst are worth dumping.
* **What is the real ticket TTL?** Binary-search the open-after-mint delay between 55 s
  and 70 s.
* **Why did one of 60 sockets die silently in the soak?** Would need the runner's own
  logs; not visible from the client.

---

## 8. Reproduce

```bash
# Requires: node >= 18, `npm i ws`, and a live Firebase ID token in .work/live-token.json
# { "token": "<JWT>", "ideId": "<ideId>" }
node .work/fleet.js 200 60000
```

`fleet.js` prints:

```
mint 200/200 in 1371ms
ws opened 200/200 in 11917ms
probe completed 200/200
distinct boot_id: 65 {...}
MemTotal(kB): {"4008652":171,"4008864":29}
nproc: {"5":29,"6":171}
hostname: {"JuiceMind":200}
model: {"AMD EPYC 7B13":171,"Intel(R) Xeon(R) CPU @ 2.20GHz":13, ...}
kernel: {"6.18.60":200}
distinct unixdir: 200
open ms p50/p90/max: 3568 6029 8651
```

Minimal ticket-only check (no container):

```js
const res = await fetch('https://ide.juicemind.com/trpc/codeRun.mintTicket?batch=1', {
  method: 'POST',
  headers: { 'content-type': 'application/json', authorization: 'Bearer <JWT>' },
  body: JSON.stringify({ 0: { ideId: '<ideId>' } }),
});
const ticket = (await res.json())[0].result.data.ticket;
```

---

## 9. Gotchas

1. **Do not measure concurrency from a browser tab.** Chrome's per-host WebSocket cap
   and its 10 s timers produced the phantom "35" ceiling. Use Node.
2. **A socket that opens is not a container that works.** Invalid tickets open and then
   close 1008. Always wait for first output, and treat a 1008 close within the first
   second as "ticket rejected".
3. **Mint first, connect later — but not too much later.** The ticket is valid for
   roughly a minute. A harness that mints 200 tickets and then connects to them
   sequentially will expire the tail. Connect as you mint.
4. **The `projectId` query parameter is decorative.** Passing a wrong or bogus value
   does not change which project is bound; the ticket decides. Sharding "by project"
   means *minting* per project.
5. **The runner binds a container per ticket, not per socket** — but two sockets with
   the same valid ticket each got their own container (different `unixdir`), so
   concurrent reuse is possible.
6. **`nproc` inside the container is not the host's CPU count.** It reports 5 or 6
   while the host CPU model varies — see [`19-fleet-ram.md`](19-fleet-ram.md).

---

## 10. Cross-links

* [`13-full-system-map.md`](13-full-system-map.md) — the four-process architecture and where the runner sits.
* [`14-auth-flow.md`](14-auth-flow.md) — ticket minting, ticket payload, the "single use" claim corrected here.
* [`16-runner-protocol.md`](16-runner-protocol.md) — WebSocket handshake, frames, `runconf.json`.
* [`19-fleet-ram.md`](19-fleet-ram.md) — per-VM memory/CPU classes and the RAM maths that used the old 35 figure.
* [`20-fleet-deepdive.md`](20-fleet-deepdive.md) — host identity (`boot_id`), node pools, host-side isolation.
* [`21-sharding.md`](21-sharding.md) — spreading load across projects instead of one.
* [`11-bench.md`](11-bench.md), [`12-fileio.md`](12-fileio.md) — earlier benching and file-IO notes.
