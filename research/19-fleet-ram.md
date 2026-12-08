# Fleet memory: what a sandbox VM really gets

**What this is.** The per-container memory and CPU budget observed from inside JuiceMind
sandbox containers, the two node pools they come from, and an honest account of what can
and cannot be computed about total fleet RAM.

**Why it matters.** The previous version of this file multiplied "~4 GB × 35 concurrent VMs"
to claim "≈134 GiB usable fleet RAM per account". Two things in that were wrong: the
35-VM figure was a browser artifact (corrected in [`18-concurrent-vms.md`](18-concurrent-vms.md)),
and the ~4 GB figure is a *sandbox limit*, not the physical RAM of the machine underneath.
This file separates "limit", "usage" and "host RAM".

---

## 1. What the container reports

Probe run inside each container (`/proc/meminfo`, `nproc`, `/proc/cpuinfo`,
`/proc/sys/kernel/hostname`, `/sys/devices/…/cpuinfo` model string,
`/proc/version`). Aggregate over a 200-container burst:

| field | value | count (N=200) |
|---|---|---:|
| `MemTotal` | `4008652 kB` | 171 |
| `MemTotal` | `4008864 kB` | 29 |
| `nproc` | 6 | 171 |
| `nproc` | 5 | 29 |
| hostname | `JuiceMind` | 200 |
| kernel | `6.18.60` | 200 |
| CPU model | `AMD EPYC 7B13` | 171 |
| CPU model | `Intel(R) Xeon(R) CPU @ 2.20GHz` | 13 |
| CPU model | `Intel(R) Xeon(R) CPU @ 2.60GHz` | 9 |
| CPU model | `Intel(R) Xeon(R) CPU @ 2.80GHz` | 7 |

`4008652 kB` = 3.824 GiB = 3914.7 MiB. The two values differ by **212 kB** (0.005 %).

---

## 2. Two node pools (verified)

| pool | CPU model | `nproc` | `MemTotal` | share in the N=200 burst |
|---|---|---:|---:|---:|
| **A** | AMD EPYC 7B13 | 6 | 4 008 652 kB | 171/200 (86 %) |
| **B** | Intel Xeon (2.20 / 2.60 / 2.80 GHz) | 5 | 4 008 864 kB | 29/200 (14 %) |

Pool B's three different clock labels are three different machine types, or the same
machine type seen with different `model` strings; **unknown** which.

The mix is **not stable**: an N=40 burst landed 40/40 on pool A, while the N=200 burst
was 171/29. The graphics host (`code-runner-graphics.juicemind.com`, N=20) was 20/20
pool A. Scheduling is presumably by availability, not by affinity.

---

## 3. `MemTotal` is a sandbox limit, not the host's RAM

**Evidence (verified):**

1. Two different CPU models with different core counts report `MemTotal` values that
   differ by 212 kB. If this were the physical RAM of the underlying machine, a
   pool-A box and a pool-B box would have to have identical RAM — and an AMD EPYC host
   and a Xeon host in the same fleet having byte-identical memory is not credible.
2. The container has **no cgroup hierarchy**: `/sys/fs/cgroup` does not exist, and
   `grep -c cgroup /proc/self/mountinfo` → `0`. `/proc/self/cgroup` lists only v1
   controller *names* with no mounted hierarchy. `/proc/pressure` does not exist.
3. `dmesg` → `Operation not permitted`. `/etc/machine-id` does not exist.
   `/proc/net/tcp` is empty (own network namespace). These are all consistent with a
   user-space kernel (gVisor/Sentry-style) rather than a plain Linux container —
   see [`20-fleet-deepdive.md`](20-fleet-deepdive.md).
4. **Allocation tests inside the sandbox (verified):**

   | allocation attempt | result |
   |---|---|
   | `bytearray(3.0 GiB)`, 1 MiB stride touched | process **SIGKILL**ed, `rc=137` (OOM) |
   | `bytearray(3.6 GiB)`, touched | process **SIGKILL**ed, `rc=137` (OOM) |
   | `bytearray(3.9 GiB)`, untouched | Python **`MemoryError`** at allocation time |
   | `Committed_AS` afterwards | `4215292 kB` — *greater than* `MemTotal` |

   A 3.9 GiB request is refused by the allocator outright while
   `/proc/meminfo` advertises 3.82 GiB total, and a 3.0 GiB *touched* allocation is
   OOM-killed. So there is a hard committed-memory ceiling of roughly the advertised
   `MemTotal`, and the *usable* amount for a single process is materially lower
   (≈2.5–3 GiB) once runtime overhead is subtracted.
5. `free -m` inside a freshly booted container: **3 914 MB total / 277 MB used**.
   `df -h` shows `tmpfs` **2.0 GB** for both `/` and `/tmp` — the root filesystem and
   `/tmp` are tmpfs, and the 2.0 GB tmpfs cap is a separate quota from the RAM cap.

**Conclusion:** the honest unit is "each sandbox may address ≈3.8 GiB of memory and
≈2 GB of tmpfs disk". It is **not** "each sandbox consumes 3.8 GiB of physical RAM" —
a container that allocates nothing costs almost nothing.

---

## 4. RAM arithmetic

What is *not* derivable: the number of containers per host and the host's physical RAM.

| quantity | status |
|---|---|
| per-sandbox memory limit | **verified** ≈ 3.82 GiB committed |
| per-sandbox tmpfs disk | **verified** 2.0 GB for `/` and `/tmp` |
| per-sandbox vCPU as seen by the sandbox | **verified** 5 (pool B) / 6 (pool A) |
| containers per host | **inferred, lower bound only** — up to **10** containers observed on a single `boot_id` in the N=200 burst |
| host physical RAM | **unknown** — not observable from inside |
| total fleet RAM | **not externally enumerable** |

Lower-bound reasoning: if a host ran the 10 containers we saw on one `boot_id`
simultaneously, and each is entitled to ≈3.8 GiB, then the host must have at least
~38 GiB of RAM *if* every container actually touched its limit. Real hosts are usually
oversubscribed on memory, so the host could be smaller; the observed peak of 10
containers per `boot_id` is a capacity signal, not proof of 10×3.8 GiB being
simultaneously resident.

Old claim, superseded:

```
35 × 3.82 GiB ≈ 134 GiB   ← wrong twice: the 35 is a browser artifact,
                              and 3.82 GiB is a limit, not a reservation.
```

Replacement statement: **from one account, we drove 200 concurrent sandboxes, each
entitled to ≈3.8 GiB of memory and 2.0 GB of tmpfs — i.e. a theoretical ceiling of
≈760 GiB of addressable memory, spread over ≥65 distinct hosts, with the actual
physical footprint unknown and almost certainly far lower because most sandboxes
allocate almost nothing.**

---

## 5. Where the fleet actually lives (verified)

```
code-runner.juicemind.com           → ghs.googlehosted.com → Google Front End
code-runner-graphics.juicemind.com  → same
ide.juicemind.com                   → Next.js app
```

`ghs.googlehosted.com` is Google's serverless load balancer front end; the backends are
autoscaled and not addressable from outside. The autoscaler's max node count — and hence
the true whole-fleet RAM — is **not observable** from the client.

`boot_id` is the only host-identity signal that leaks through
(see [`20-fleet-deepdive.md`](20-fleet-deepdive.md)); we use it as a node counter.

---

## 6. Evidence index

| Claim | Status | Source |
|---|---|---|
| `MemTotal` ∈ {4 008 652, 4 008 864} kB | **verified** | `.work/fleet.js 200 60000` aggregate |
| `nproc` ∈ {5, 6}; two CPU pools | **verified** | same |
| hostname always `JuiceMind`; kernel always `6.18.60` | **verified** | same |
| No cgroup hierarchy, no `/proc/pressure`, `dmesg` denied | **verified** | `.work/memprobe2.js`, `.work/gvisor.js` |
| 3.9 GiB alloc → `MemoryError`; 3.0/3.6 GiB touched → SIGKILL 137 | **verified** | `.work/memlimit.js`, `.work/memlimit3.js` |
| `Committed_AS` (4 215 292 kB) > `MemTotal` | **verified** | `.work/memlimit.js` |
| tmpfs 2.0 GB on `/` and `/tmp` | **verified** | `.work/memlimit3.js` |
| `MemTotal` is a sandbox limit, not host RAM | **inferred** (strongly supported by the four independent signals above) | — |
| Sandbox uses a user-space kernel (gVisor/Sentry-like) | **inferred** | no cgroups, no `/etc/machine-id`, `dmesg` denied, kernel string `root@google` |
| Host RAM ≥ ~32–64 GiB | **inferred, weak** | 10 containers/host observed × 3.8 GiB entitlement |
| Whole-fleet RAM | **not observable** | Google Front End / autoscaler, no admin API |

---

## 7. Reproduce

```bash
node .work/fleet.js 200 60000     # prints MemTotal / nproc / hostname / model / kernel histograms
node .work/memlimit3.js            # allocation-boundary probe
node .work/memprobe2.js            # cgroup / pressure / machine-id presence
```

`memlimit3.js` inner script (runs inside the container):

```bash
for G in 3.0 3.6 3.9; do
  out=$(python3 -c "import sys;n=int(float(sys.argv[1])*1024**3);b=bytearray(n);print('ALLOC-OK',sys.argv[1])" "$G" 2>&1)
  echo "G=$G rc=$? :: $(echo "$out" | tail -1)"
done
head -4 /proc/meminfo
```

---

## 8. Gotchas

1. **Do not read `MemTotal` as host RAM.** It is the sandbox's own allowance; two totally
   different CPU models report it to within 0.005 %.
2. **`nproc` is the sandbox's CPU count, not the host's.** The host model string is
   visible in `/proc/cpuinfo` but the core count is what the sandbox is given.
3. **There is no cgroup inside the sandbox**, so `/sys/fs/cgroup/memory/memory.limit_in_bytes`
   is not the way to find the limit — brute-force allocation is.
4. **`/tmp` is a 2 GB tmpfs**, not the disk. Writing a big file into the container can
   fail with ENOSPC long before any RAM limit is reached.
5. **Memory errors look like two different failures**: `MemoryError` (allocation
   refused) and SIGKILL/137 (limit exceeded after pages were touched). Both mean
   "over the line", not "out of memory on the host".
6. **The old "134 GiB per account" figure should not be quoted.** See §4.

---

## 9. Open questions

* Exact committed-memory ceiling: 3.6 GiB is killed, 3.9 GiB is refused, so the
  boundary is between. Binary-search 3.6–3.9 GiB.
* How much of the 3.82 GiB is available to a *user* process once the sandbox runtime,
  the terminal server and the shell are resident? Unmeasured.
* Host RAM: not observable. A multi-day soak that pins many containers to one `boot_id`
  and watches the host degrade would bound it indirectly.
* Does `enableGraphics=true` (the graphics host) change the memory or tmpfs allowance?
  Not measured — the N=20 graphics burst reported identical `MemTotal`/`nproc` to the
  plain host.
* Is the tmpfs 2.0 GB limit per-container or per-host? Not measured.

---

## 10. Cross-links

* [`18-concurrent-vms.md`](18-concurrent-vms.md) — the corrected concurrency numbers (no 35-VM cap).
* [`20-fleet-deepdive.md`](20-fleet-deepdive.md) — host identity, `boot_id` counting, node pools, isolation.
* [`21-sharding.md`](21-sharding.md) — spreading a burst over several projects.
* [`13-full-system-map.md`](13-full-system-map.md) — where the runner sits in the architecture.
* [`04-container.md`](04-container.md) — earlier bubblewrap/overlay notes.
* [`05-subrunner.md`](05-subrunner.md) — the in-container agent that owns the terminal.
