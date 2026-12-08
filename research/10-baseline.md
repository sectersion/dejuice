# Plain-container baseline

One-line: the fact sheet for a *non-graphics* JuiceMind container — what is in it, what it can do, and what it cannot — as measured inside our own sandbox on 2026-12-07.

Why it matters: every claim about the platform has to be checked against the simplest possible container first. If a feature works on the plain host, the graphics stack is not involved; if it fails only there, the difference is the X/VNC layer. This file is the control for [09-graphics-stack.md](09-graphics-stack.md) and the input to [04-container.md](04-container.md).

## Identity

**verified** (live, plain `code-runner` host, 2026-12-07):

| Fact | Value |
|---|---|
| uid / gid | `uid=1000(JuiceMind) gid=1000(JuiceMind)` |
| Workdir | `/root/JuiceMind/project` (`--chdir`) |
| `HOME` | `/root` |
| Hostname | `JuiceMind` |
| Kernel | `Linux JuiceMind 6.18.60 #1 SMP Fri Nov 6 01:00:46 UTC 2026 x86_64` |
| Project dir mode | `2755 JuiceMind JuiceMind /root/JuiceMind/project` |
| File mode | `-rwxrwx--- JuiceMind JuiceMind main.py` (770) |
| `/etc/os-release` | absent — the image is minimal, distro unknown from inside |
| `/tmp` | `tmpfs 2.0G` (`df -h /tmp`) |

## Runtime configuration

**verified** — the `runconf.json` of a plain `shell_runner` run, verbatim:

```json
{"runHash":"8pKqYX","projectId":"j6d0282b04a0-b0389-405b0-9a0c08-470118b08763d0","filename":"main.py","language":"shell_runner","extraFiles":[],"stdin":null,"executionMode":"interactive","command":null,"debugMode":false,"graphicsMode":false}
```

`graphicsMode:false` is the plain host's marker. The graphics host's runconf is identical except `graphicsMode:true` and a different `runHash`.

## What is present

**verified**:

| Component | Plain container | Graphics container |
|---|---|---|
| `DISPLAY` | unset (`DISPLAY=[]`) | `:1` |
| `/tmp/.X11-unix` | absent | present (`X1`, `X1-lock`) |
| X / VNC processes in pid 1 | **0** matches for `vnc\|tigervnc\|websockify\|Xvfb` | tigervncserver, websockify, socat, pulseaudio |
| `/tmp` contents | `cyber_bashrc`, `fonts`, `runconf.json`, our probe scripts | the above plus `audio_<runHash>/`, `.X11-unix/`, `.X1-lock` |
| fluxbox | absent | present |
| audio socket | absent | `/unixdir/<runHash>/audio.sock` |

## What the container can do

**verified**:

- Run bash and any installed interpreter (Python 3.10.12, Node v22.23.5, OpenJDK 17.0.21.1, .NET 10.0.115 — see [04-container.md](04-container.md)).
- Write inside the project directory (`/root/JuiceMind/project`, mode 2755, owned by uid 1000).
- Write anywhere in `/tmp` (2 GiB tmpfs) and `/var` (tmpfs).
- Read the whole read-only base image.
- Use `/unixdir/<runHash>` (bind-mounted, per-run) — the runner's messaging socket lives there.

## What the container cannot do

**verified**:

| Capability | Result |
|---|---|
| DNS | `socket.gaierror: [Errno -3] Temporary failure in name resolution`; `curl: (6) Could not resolve host: example.com`; `/etc/resolv.conf` does not exist |
| Network routes | `/proc/net/route` has no entries (header only) |
| Become root | `sudo -n id` → `sudo: The "no new privileges" flag is set, which prevents sudo from running as root.` |
| Write outside the project and `/tmp` | read-only binds (`/usr`, `/etc`, `/root/runner`, …) |
| See the display | no `DISPLAY`, no X socket — a GUI program dies with `unable to open display ":1"` |
| Write a file > 1 GiB | `ulimit -f` = 1 048 576 blocks = 1 GiB |

## Per-run isolation

**verified** — each WebSocket connection produces a new container:

- a new `runHash` (`8pKqYX` in one session, `nJEYOH` in another),
- a new `/unixdir/<runHash>` directory,
- a new pid 1,
- a fresh `/tmp` (2 GiB tmpfs, only `cyber_bashrc`, `fonts`, `runconf.json` at the start).

The only thing carried across runs is the project directory, which comes from the host via `--bind /mnt/teamsProjects/<mangled-id>/JuiceMind /root/JuiceMind/project`.

## Evidence

**verified** — every row above was read on 2026-12-07 from a plain container, by writing a probe script into the container over the `shell_runner` socket and running it:

```
node tools/gshell.js …            # graphics container (gshell.js)
node - <<'EOF' … WebSocket … EOF   # plain container, shell_runner
```

The probe script (`tr '\0' '\n' < /proc/1/cmdline`, `df -h /tmp`, `nproc`, `/proc/meminfo`, `/proc/cpuinfo`, `stat` on the project dir, `ulimit -a`, `uname -a`) is reproduced in [04-container.md](04-container.md)'s "Reproduce" section.

`tools/explore_sandbox.py` is the earlier, shorter version of the same probe — paste it into `main.py` and press Run in the IDE.

**inferred** — that `/tmp` being 2 GiB and the fsize limit being 1 GiB are policy choices of the platform rather than of the underlying GKE node (the node's RAM is far larger than the container's 4 GiB).

## Reproduce

```
node tools/explore_sandbox.py
```

prints `whoami/id/pwd`, a filtered environment, a redacted `/tmp/runconf.json`, the process list, the display probe, the filesystem listing, and a short DNS check — with tokens and ticket-shaped strings replaced by `[REDACTED]` by the script's own regex.

## Gotchas

- **`~` is not the project directory.** `HOME=/root`, the project is `/root/JuiceMind/project`. Relative paths from `~` land outside the project.
- **The shell prompt colour codes are part of the protocol.** `~/JuiceMind/project$` arrives wrapped in `\u001b[1;34m … \u001b[0m`.
- **DNS failures are the default, not a fault.** Scripts that assume the internet will fail here by design.
- **`sudo` is installed and configured but inert.** `no_new_privs` from `--unshare-all` blocks it.
- **A fresh container per connection** means a "second attempt" is really a second container with an empty `/tmp`.
- **The plain host has no `DISPLAY`**, so `DISPLAY=:1` is a graphics-host-only affordance.

## Open questions

- Whether the 2 GiB `/tmp` tmpfs is a fixed platform policy.
- Whether `/mnt/teamsProjects/<id>` is shared between concurrent runs of the same project (it is a bind, so writes are host-visible).
- Whether the image is Debian-based (`/etc/os-release` is missing, but `apt`-style paths exist in the image layout) — unverified from inside.
- Whether the container can reach anything on the host's loopback (e.g. the platform's own services) — `--unshare-net` suggests not.

## See also

- [04-container.md](04-container.md) — the full container anatomy
- [09-graphics-stack.md](09-graphics-stack.md) — the graphics counterpart
- [11-bench.md](11-bench.md) — CPU/memory sizing of these containers
- [05-subrunner.md](05-subrunner.md) — what runs inside
- [13-full-system-map.md](13-full-system-map.md) — where the container sits in the whole system
