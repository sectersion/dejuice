# Fleet deep-dive: host identity, node pools, container internals

**What this is.** How a JuiceMind sandbox container is identified from the inside, how
many distinct *hosts* back a burst of containers, what the host's kernel and filesystem
layer look like, and what a sustained soak shows.

**Why it matters.** Everything about JuiceMind's scale is inferred from the only host
identifier that leaks through the sandbox boundary — `/proc/sys/kernel/random/boot_id`.
This file establishes that identifier, calibrates it (containers-per-host), and records
everything else the container exposes (kernel build, overlay layers, process list,
namespace isolation).

---

## 1. Host identity: only `boot_id` works

| candidate identifier | result | status |
|---|---|---|
| `hostname` | always `JuiceMind` (200/200) | **verified** — useless as a host key |
| `cat /proc/sys/kernel/hostname` | `JuiceMind` | **verified** — same |
| `cat /etc/machine-id` | *No such file or directory* | **verified** — absent |
| `uname -n` | `JuiceMind` | **verified** |
| `/proc/sys/kernel/random/boot_id` | distinct UUID per host | **verified** — the usable key |
| `/proc/cpuinfo` `model name` | 4 distinct values | **verified** — pool hint only |
| `/proc/version` | identical on every host | **verified** — no info |
| MAC / interface addresses | `/proc/net/tcp` empty, own netns | **verified** — not reachable |
| `/proc/1/cmdline` `unixdir/<rand>` | unique per *container* | **verified** — container key, not host key |

**`boot_id` is per *host*, not per container** — that is the whole point of using it:
N containers landing on the same host report the same UUID.

---

## 2. Containers per host (verified)

Burst sizes measured with `.work/fleet.js` (all on `code-runner.juicemind.com`):

| N | distinct `boot_id` | containers / host | notes |
|---:|---:|---:|---|
| 10 | 5 | 2.0 | |
| 20 | 10 | 2.0 | **graphics host** (`enableGraphics=true`) |
| 40 | 13 | 3.1 | 40/40 on AMD EPYC pool |
| 120 | 28 | 4.3 | |
| 200 | 65 | 3.1 | busiest single host hosted **10** containers |
| 200 (repeat, earlier run) | 42 | 4.8 | |

Range observed: **1–10 containers per host**, typical 2–5. The fleet grows by *adding
hosts*, not by packing harder: doubling N roughly doubles the host count.

### 2.1 Hosts are long-lived and shared between runs

`boot_id` values recur across separate bursts minutes apart:

* `203e3bae-1ae7-4066-a07f-958f7663ea4b` — present in the N=40 run (×1) **and** the later
  N=200 run (×7).
* `56d572e8-146b-4cd8-8214-c978214b83aa` — N=200 run (×2), and the same host also served
  the N=200 repeat run.
* `942454e6-0b13-4051-a4ec-b47b1dc1677b`, `bbc400fb-d2e3-413e-b406-f148926c38fa`,
  `f7099297-0fde-46ad-9b32-f0d77119df54`, `f9b0712d-975d-4bba-bbd2-c751c7a90e55` … appeared
  in both the N=40 and N=200 runs.

So the pool is **not** per-session scratch space: the same machines serve consecutive
bursts. That also means a burst is placed on a *shared* fleet — other users are very
likely on the same hosts, which is why "how many VMs can I have" is a soft/oversubscribed
question rather than a reserved-capacity one.

**Inferred (strongly supported):** `boot_id` here identifies a *host kernel instance*.
Because the fleet is shared and elastic, `boot_id` count is a lower bound on the number
of machines involved, and containers-per-host is a lower bound on real density (we only
see our own containers).

---

## 3. Container internals (verified)

Everything below was read from inside a live container over the runner WebSocket.

### 3.1 Kernel

```
$ uname -a
Linux JuiceMind 6.18.60 #1 SMP Fri Nov  6 01:00:46 UTC 2026 x86_64 x86_64 x86_64 GNU/Linux

$ cat /proc/version
Linux version 6.18.60 (root@google) (gcc-14 (Debian 14.2.0-19) 14.2.0) ...
```

`root@google` and a 2026-11-06 build date indicate a **custom kernel image built by
Google**, not a stock distribution kernel. The host is deliberately anonymised
(`hostname = JuiceMind` everywhere).

### 3.2 Isolation: user-space-kernel signatures

| probe | result |
|---|---|
| `ls /sys/fs/cgroup` | *No such file or directory* |
| `grep -c cgroup /proc/self/mountinfo` | `0` |
| `cat /proc/self/cgroup` | v1 controller **names** only, no mounted hierarchy |
| `ls /proc/pressure` | *No such file or directory* |
| `dmesg` | *Operation not permitted* |
| `cat /etc/machine-id` | *No such file or directory* |
| `cat /proc/net/tcp` | header only (empty) |
| `ps -eo pid,comm` | `bwrap`, `node`, `bash` only |

A normal Linux container (even rootless) exposes a cgroup hierarchy and a readable
`/proc/pressure`. Their total absence, plus `dmesg` denial and the `root@google` kernel
string, is the classic signature of a **user-space kernel (gVisor/Sentry-style) with a
filtered `/proc`**. The `bwrap` process in the list is the bubblewrap sandbox *inside*
that kernel.

> **Status: inferred.** We did not find a gVisor marker file, `runsc` binary, or
> `SENTRY`/`Gvisor` string in `/proc`. The evidence above is strong but circumstantial.
> See §7 for how to confirm.

### 3.3 Filesystem layers

`/proc/self/mounts` shows overlay mounts whose backing paths are visible:

```
lowerdir=/mnt/riptide/0
upperdir=/tmp/fs/0/upper
workdir=/tmp/fs/0/work
```

* `/mnt/riptide/<n>` — the **read-only image store**. The directory name `riptide` is the
  only internal Google project codename we have seen leak out of the platform; it appears
  in `lowerdir` for the root filesystem and for `/usr/share/fonts`.
* `/tmp/fs/<n>/upper` and `/tmp/fs/<n>/work` — the per-container overlay writable layer
  and work dir.
* The numeric suffix (`0`) was `0` in every container we looked at, so it is **not** a
  per-container discriminator.
* `/` and `/tmp` are `tmpfs` with a **2.0 GB** cap (see
  [`19-fleet-ram.md`](19-fleet-ram.md)).

### 3.4 Process list

Only three processes are visible:

```
bwrap
node
bash
```

`bwrap` is the bubblewrap wrapper, `node` is the in-container runner/agent
(see [`05-subrunner.md`](05-subrunner.md)), `bash` is the shell the terminal drives.
The container's `/proc` is filtered — a real Linux container would show the whole host
process tree unless explicitly masked.

### 3.5 Container identity

`/proc/1/cmdline` contains a `unixdir/<6-char-random>` path. It was **unique for all
200 containers** in the N=200 burst, i.e. it identifies the container's private socket
directory — one container per WebSocket.

---

## 4. Soak (verified)

`.work/soak.js`: 60 sockets opened against one project and held.

| metric | value |
|---|---|
| sockets opened | 60/60 |
| still alive after a **180 s** hold | **59/60** |
| failure mode of the one that died | closed **silently** — no error frame, no close code surfaced to the client |
| client-side symptoms | none (no memory growth, no back-pressure) |

This is a 3-minute soak, not a durability test. It does establish that:

* sockets are **not** reaped on a short idle timer (a 3-minute hold is safe);
* there is no visible "max lifetime" enforcement inside 3 minutes.

---

## 5. Node pools (summary; detail in `19-fleet-ram.md`)

| pool | CPU model | `nproc` | `MemTotal` | share at N=200 |
|---|---|---:|---:|---:|
| A | AMD EPYC 7B13 | 6 | 4 008 652 kB | 86 % |
| B | Intel Xeon @ 2.20 / 2.60 / 2.80 GHz | 5 | 4 008 864 kB | 14 % |

The graphics host (`code-runner-graphics.juicemind.com`) drew only from pool A in the
N=20 sample.

---

## 6. What changed vs. the previous version of this file

| previous claim | now | why |
|---|---|---|
| "8 backing nodes served 35 containers" | 5→65 distinct `boot_id` for N=10→200; 1–10 containers per host | the old sample was N=35 from a browser and hit a client-side ceiling before the fleet was exercised |
| "/etc/machine-id unreadable → traceback" | file is simply absent; `boot_id` is the only key | re-measured |
| "cgroup empty (gVisor/Firecracker-style isolation)" | cgroup hierarchy genuinely absent, `dmesg` denied, `/proc/pressure` absent, kernel built by `root@google` | more probes; "Firecracker" is *not* supported by the evidence — Firecracker is a KVM microVM and would expose a real cgroup hierarchy and a real `/proc` |
| "Soak: not yet run long-hold" | 60 sockets × 180 s, 59/60 alive | actually run |
| "8 nodes × 16 GB assumed host" | host RAM still **unknown**; only a lower bound of ≥10 containers/host | assumption was never measured; now labelled as inference |

---

## 7. How to confirm the gVisor hypothesis

Nothing here is conclusive. Candidate checks, in order of cheapness:

```bash
# inside a container
ls /proc/self/ | head -50                 # look for sentry / gvisor artefacts
cat /proc/sys/kernel/{version,osrelease,hostname}
ls /dev/shm /dev 2>&1 | head -20
cat /proc/self/status | grep -i seccomp   # seccomp is available on gVisor
dmesg 2>&1 | head -2                      # expect: operation not permitted
cat /proc/1/maps 2>&1 | head -5           # gVisor's own mappings
cat /proc/sys/kernel/random/boot_id       # the host key
```

Outside the container, the host's response headers (`Server`, `X-…`) from
`code-runner.juicemind.com` might name the sandbox technology.

---

## 8. Evidence index

| Claim | Status | Source |
|---|---|---|
| hostname always `JuiceMind`, `/etc/machine-id` absent | **verified** | `.work/fleet.js`, `.work/gvisor.js` |
| `boot_id` is a per-host key; 1–10 containers per host | **verified** | `.work/fleet.js` at N=10/40/120/200 + graphics N=20 |
| Same `boot_id` values recur across separate bursts | **verified** | comparison of N=40 and N=200 tallies |
| Kernel `6.18.60`, built by `root@google`, gcc-14 / Debian 14.2.0 | **verified** | `.work/gvisor.js` |
| No cgroups, no `/proc/pressure`, `dmesg` denied, empty `/proc/net/tcp` | **verified** | `.work/memprobe2.js`, `.work/gvisor.js` |
| Overlay `lowerdir=/mnt/riptide/0`, `upperdir=/tmp/fs/0/upper` | **verified** | `.work/gvisor.js` `/proc/self/mounts` |
| Process list = `bwrap`, `node`, `bash` | **verified** | `.work/gvisor.js` |
| `unixdir/<rand>` unique per container | **verified** | `.work/fleet.js` tally (200 distinct) |
| 60-socket 180-s soak → 59/60 alive | **verified** | `.work/soak.js` |
| User-space kernel (gVisor/Sentry) | **inferred** | §3.2 evidence, no positive marker found |
| Host RAM ≥ 32–64 GiB | **inferred, weak** | ≥10 containers/host × 3.8 GiB entitlement |
| Host CPU count | **unknown** | `nproc` reports the sandbox's share, not the host's |
| Whole-fleet size / autoscaler max | **not observable** | Google Front End, no admin API |

---

## 9. Reproduce

```bash
node .work/fleet.js 10  30000
node .work/fleet.js 40  45000
node .work/fleet.js 200 60000
node .work/soak.js                 # 60 sockets, 180 s hold
node .work/gvisor.js               # kernel/cgroup/mounts/process probes
```

Graphics-host variant (patch `PLAIN` to `wss://code-runner-graphics.juicemind.com/` and
add `enableGraphics: 'true'` to the query string) — `.work/fleetg.js` does this.

---

## 10. Gotchas

1. **`boot_id` is the only host key.** Everything else (`hostname`, `machine-id`,
   `uname -n`) is constant or absent.
2. **The fleet is shared and elastic.** The same hosts serve consecutive bursts, so
   "my containers" ≠ "my machines", and counts are lower bounds.
3. **Containers are one-per-socket**, but a *ticket* can back several concurrent sockets
   ([`18-concurrent-vms.md`](18-concurrent-vms.md)) — so "ticket count" and "container
   count" can diverge.
4. **The graphics host is not a separate pool.** It drew from the same AMD pool with the
   same memory/CPU limits in the N=20 sample; its difference is the X server, not the
   hardware.
5. **`/proc` is filtered.** `ps` shows three processes; do not read that as "the host has
   three processes".
6. **Do not repeat the old "8 nodes / 16 GB assumed host" arithmetic.** It was an
   assumption; the host RAM is still unknown.

---

## 11. Open questions

* Is the sandbox gVisor/Sentry, or something custom? (§7)
* How many *total* machines does the fleet have? Only reachable by minting a very large
  burst and counting distinct `boot_id`s — but our containers are a lower bound on
  density, so the number would be an upper bound on machines.
* Does the container's `/mnt/riptide/<n>` index ever differ from `0`? Always `0` in our
  samples — is it a node index? If so, it would give a *host index* directly.
* What is the idle lifetime of a container (as opposed to a socket)? The 180 s soak
  showed sockets survive 3 min; containers may be recycled on a different schedule.
* Why did one of 60 sockets close silently? Runner-side idle reaping is the likely
  explanation but is unconfirmed.
* Do the three Intel `@ 2.20 / 2.60 / 2.80 GHz` model strings correspond to three
  distinct machine types?

---

## 12. Cross-links

* [`19-fleet-ram.md`](19-fleet-ram.md) — memory limits, node pools, RAM arithmetic.
* [`18-concurrent-vms.md`](18-concurrent-vms.md) — concurrency sweep, ticket TTL, soak.
* [`21-sharding.md`](21-sharding.md) — spreading load across projects.
* [`16-runner-protocol.md`](16-runner-protocol.md) — the WebSocket/terminal protocol used to run these probes.
* [`04-container.md`](04-container.md), [`05-subrunner.md`](05-subrunner.md) — bubblewrap command line and the in-container agent.
* [`13-full-system-map.md`](13-full-system-map.md) — architecture overview.
