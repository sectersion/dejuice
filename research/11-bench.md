# Runner bench

One-line: what a single JuiceMind container is worth in CPU and memory, and the concurrency the fleet sustained — small numbers, one datapoint at a time.

Why it matters: the container size decides how many parallel runs a project can hold, and the parallel-run ceiling decides how much of the fleet one account can reach. These are the numbers behind [18-concurrent-vms.md](18-concurrent-vms.md), [19-fleet-ram.md](19-fleet-ram.md) and [20-fleet-deepdive.md](20-fleet-deepdive.md).

**Policy: own account only, one datapoint at a time, no load testing.** The fleet is a shared production service; the concurrency numbers below come from short bursts, not sustained load.

## Container size

**verified** inside a plain container on 2026-12-07:

| Metric | Value |
|---|---|
| `nproc` | 6 |
| CPU model | `AMD EPYC 7B13` |
| `MemTotal` | `4 008 652 kB` (≈ 3.82 GiB) |
| `MemAvailable` | `3 388 160 kB` (≈ 3.23 GiB) |
| `/tmp` | tmpfs, 2.0 GiB |
| fsize limit | 1 GiB |

## The fleet is not homogeneous

**verified** across many runs (2026-12-07) — two distinct host classes serve the same product:

| Pool | CPU | vCPU visible | `MemTotal` |
|---|---|---|---|
| A | AMD EPYC 7B13 | 6 | 4 008 652 kB |
| B | Intel Xeon @ 2.80 GHz | 5 | 4 008 864 kB |

Both are ~3.82 GiB. The container sees a fixed memory class; the vCPU count varies with the host type (5 or 6). This matches a Cloud Run / GKE-style allocation where the *host* varies but the *container* limit does not.

**verified** — 35 parallel runs produced 8 distinct `/proc/sys/kernel/random/boot_id` values, i.e. ~4–5 containers per backing node. `/etc/machine-id` is not present in the container (traceback on read) and `/proc/self/cgroup` is empty, so the isolation is gVisor/Firecracker-style rather than plain cgroup v2.

## Throughput datapoint

Earlier single-run measurements (2026-12-06 / 07, own sandbox, python):

| Workload | Time |
|---|---|
| sum of squares 1..2 000 000, single thread | 0.39 s (2026-12-06) |
| same workload | 0.19 s (2026-12-07) |

Two samples of the same workload differ by 2×, on different host classes and at different times. Treat the absolute numbers as noise: they are only useful as a sanity check that the container is not throttled to a fraction of a core.

**inferred** — that the CPU quota is close to the number of visible cores rather than a smaller slice: a pure-Python tight loop at 0.19–0.39 s for 2 M iterations is roughly native speed for a modern core, so at least one full core is available. The exact quota (`cpu.max`) was never read from inside.

## Concurrency

**verified** (single account, single IP, single `ideId`):

| Test | mint | WS connected |
|---|---|---|
| 10 sequential | 10/10 | 10/10 |
| 20 parallel | 20/20 | 20/20 |
| 50 parallel | 50/50 | **35/50** |
| 40 parallel, 2 projects (20+20) | 40/40 | 33/40 (17 + 16) |

Readings:

- `codeRun.mintTicket` never refused up to 50 parallel mints (all 200).
- The ceiling is on the socket: ~33–35 concurrent connections from one account/IP.
- The ceiling is **not** per project — two projects gave the same total, so it is per user/IP/gateway.
- The failures looked like `ws-error` or a 10 s timeout with no output; close codes were not captured, so whether the server refuses with 1008/1013 (policy) or just drops is unknown.

**inferred** — that the limit is a gateway-side per-IP connection cap rather than a per-project quota: the same total appeared with one project and with two, and minting was never throttled.

## Evidence

**verified** — the container-size table was read inside our own plain container on 2026-12-07 with `tools/gshell.js`: `nproc`, `/proc/meminfo`, `grep -m1 'model name' /proc/cpuinfo`, `df -h /tmp`, `ulimit -f`. The host-class table (AMD vs Intel) is the union of the same probe across many runs; every run was logged with its own `MemTotal` and CPU model string.

**verified** — the boot-id spread (8 distinct `boot_id`s over 35 runs) was collected by reading `/proc/sys/kernel/random/boot_id` at the start of each run in the burst, using `lib/pool.js`.

**verified** — the concurrency table is the recorded outcome of the four bursts (10 sequential, 20 parallel, 50 parallel, 40 parallel over 2 projects), each counting successful `codeRun.mintTicket` calls and successful WebSocket opens. The mint counts are exact; the socket counts are what the client observed.

**inferred** — the ~33–35 ceiling is a per-IP/per-user gateway limit rather than a per-project quota. Reasoning: the total was the same for one project and two, and minting never failed. The alternative — a per-node or per-region limit — was not tested.

## Reproduce

Container size, one container, no load:

```bash
export JUICEMIND_TOKEN=<JWT> JUICEMIND_IDE_ID=<ideId>
node tools/gshell.js "nproc" "grep MemTotal /proc/meminfo" "grep -m1 'model name' /proc/cpuinfo" "df -h /tmp"
```

Throughput datapoint — put this in `main.py`, press Run, read the console:

```python
import time
t = time.time()
sum(i * i for i in range(2_000_000))
print(time.time() - t)
```

Concurrency, one account, short burst (see `lib/pool.js`):

```js
const { burst } = require('./lib/pool');
burst({ ideId: '<ideId>', mangledProjectId: '<mangled>', count: 10, timeoutMs: 12000 })
  .then(r => console.log(r.ok, '/', r.count));
```

`lib/shard.js shardBurst` does the same across several shards (projects).

## Gotchas

- **A run's container is not the host.** `nproc` inside the container (5 or 6) is the cgroup view, not the node's core count; `MemTotal` is the container limit, not the node's RAM.
- **Two samples of the same benchmark differed by 2×.** Do not publish a single number as "the" benchmark.
- **The parallel ceiling is not per project.** If you were planning to shard across projects to get more VMs, that plan does not work — see [21-sharding.md](21-sharding.md).
- **Bursts of 50 leave 15 sockets hanging.** Time them out; a leaked socket holds a container.
- **`MemAvailable` is not a reservation.** It is what the kernel happened to have free at that moment.

## Open questions

- The actual CPU quota (`/sys/fs/cgroup/cpu.max` was never readable from inside).
- The exact close codes for refused connections (needed to tell a policy block from a timeout).
- Whether the ceiling moves with a second account, a second IP, or staggered starts — the natural next experiment.
- Sustained behaviour: we never held 35 sockets open for more than a few seconds.
- The node-level capacity behind the pool (needs platform metrics, not a client probe).

## See also

- [10-baseline.md](10-baseline.md) — the container fact sheet this bench was cut from
- [18-concurrent-vms.md](18-concurrent-vms.md) — the concurrency test in detail
- [19-fleet-ram.md](19-fleet-ram.md) — fleet RAM arithmetic
- [20-fleet-deepdive.md](20-fleet-deepdive.md) — node identification, boot ids, soak plan
- [21-sharding.md](21-sharding.md) — why sharding by project does not help
