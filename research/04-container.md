# Container breakdown

One-line: how a JuiceMind run is wrapped — the bubblewrap sandbox, its mounts, its identity, its limits, and what the runner leaves behind in `/tmp`.

Why it matters: the container is the trust boundary. Knowing exactly which paths are read-only, which env vars are set, and that there is no network egress tells you what a script can and cannot do, and explains several "it worked in the browser but not in my script" failures.

Everything below was read from inside **our own** sandbox container on 2026-12-07.

## Sandbox shape

**verified** — the container's pid 1 is bubblewrap:

```
bwrap --unshare-all --new-session --die-with-parent … /bin/bash -c '<bootstrap>' 
```

wrapped in `prlimit --fsize=1073741824` (see `SUDO_COMMAND` in the environment of pid 1, which records the full pre-`sudo` command line).

| Aspect | Value | Status |
|---|---|---|
| Isolation | `bwrap --unshare-all --new-session --die-with-parent` | verified |
| Filesystem | `/usr` is a read-only overlay; `/tmp` and `/var` are tmpfs; `/proc` is a new procfs | verified |
| Identity | `--uid 1000 --gid 1000`, `id` → `uid=1000(JuiceMind) gid=1000(JuiceMind)` | verified |
| Hostname | `--hostname JuiceMind`; `/proc/sys/kernel/hostname` → `JuiceMind` | verified |
| Entry point | `node /root/runner/subrunner.cjs` (the last token of the bootstrap script) | verified |
| Exit | `--die-with-parent`: when the launcher dies, the container dies | verified |

### The bootstrap script

`/bin/bash -c` receives one long script that prepares the container before the runner starts. The parts that matter:

```sh
echo 'root:x:0:0:root:/root:/bin/bash
JuiceMind:x:1000:1000:JuiceMind User:/root/JuiceMind:/bin/bash' > /etc/passwd
mkdir -p /etc/sudoers.d && echo "JuiceMind ALL=(ALL) NOPASSWD:ALL" > /etc/sudoers.d/JuiceMind && chmod 440 …
mkdir -p /root/JuiceMind/project && chown -R 1000:1000 /root/JuiceMind && chmod 700 /root/JuiceMind && chmod 755 /root/JuiceMind/project
echo "127.0.0.1 localhost" > /etc/hosts && echo "127.0.0.1 JuiceMind" >> /etc/hosts
… pulseaudio null sink virtual_speaker + parec → /unixdir/<id>/audio.sock
… websockify -D --web=/usr/share/novnc/ 6080 localhost:5901
… tigervncserver -localhost no -SecurityTypes None -geometry 1280x728 -xstartup /opt/xstartup -fg :1
… socat UNIX-LISTEN:/unixdir/<id>/vnc.sock TCP:localhost:5901
until /app/utils/x11_ready; do sleep 0.1; done && node /root/runner/subrunner.cjs
```

The graphics-only parts (pulseaudio, websockify, tigervncserver, socat) are present in the graphics container and absent in the plain one — see [09-graphics-stack.md](09-graphics-stack.md).

## Mounts

**verified** — from `/proc/self/mountinfo` and the `bwrap` argument list:

| Path | Mode | Notes |
|---|---|---|
| `/usr`, `/bin`, `/lib`, `/lib64`, `/usr/share`, `/usr/local`, … | `--ro-bind-try` | the base image, read-only |
| `/usr/share/fonts`, `/etc/fonts` | `--ro-bind` | fontconfig for the browser-facing apps |
| `/tmp` | `--tmpfs` | writable, mode 755, owned by uid 1000 |
| `/var` | `--tmpfs` | writable |
| `/proc` | `--proc` | |
| `/dev` | `--dev` | |
| `/root/JuiceMind/project` | `--bind` from `/mnt/teamsProjects/<mangled-id>/JuiceMind` | **the project directory, read-write** |
| `/unixdir/<runHash>` | `--bind` | per-run socket directory: `messaging.sock`, `audio.sock`, `vnc.sock` |
| `/tmp/runconf.json` | `--ro-bind` from `/tmp/runconf_<runHash>.json` | the runner's config, read-only |
| `/root/runner` | `--ro-bind` from `/app/subrunner/dist` | the runner bundle — **platform code, do not copy** |
| `/root/java-debugger` | `--ro-bind` from `/app/java-debugger` | |
| `/root/.fluxbox/init`, `/root/.fluxbox/apps` | `--ro-bind` (graphics only) | **read-only** — see gotchas |
| `/opt/xstartup` | `--ro-bind` from `/app/.vnc/xstartup` (graphics only) | read-only |
| `/usr/local/lib/juicemind-pyshims` | on `PYTHONPATH` | contains exactly one file: `webbrowser.py` |

## Environment

**verified** — from `/proc/1/environ` and `bwrap --setenv`:

| Var | Value |
|---|---|
| `HOME` | `/root` |
| `USER` | `root` (the passwd entry for uid 1000 is `JuiceMind`, home `/root/JuiceMind`) |
| `SHELL` | `/bin/bash` |
| `PYTHONPATH` | `/usr/local/lib/juicemind-pyshims` |
| `NODE_PATH` | `/usr/lib/node_modules` |
| `JAVA_HOME` | `/usr/lib/jvm/java-17-openjdk-arm64` |
| `LANG` / `LC_ALL` / `LANGUAGE` | `en_US.UTF-8` / `en_US.UTF-8` / `en_US:en` |
| `DISPLAY` | `:1` in the graphics container, **unset** in the plain one |
| `SDL_VIDEODRIVER` | `x11` (graphics only) |
| `JM_MESSAGING_SOCKET` | `/unixdir/<runHash>/messaging.sock` |
| `JM_BROKER_SOCKET` | same path |
| `XDG_RUNTIME_DIR` | `/tmp/runtime-JuiceMind` |
| `PULSE_*` | `/tmp/audio_<runHash>/pulse*` (graphics only) |
| `DOTNET_*` | telemetry/no-first-run switches |

## Toolchain present

**verified**:

| Tool | Version |
|---|---|
| Python | 3.10.12 (`/usr/bin/python3`) |
| Java | OpenJDK 17.0.21.1 (arm64 image) |
| Node | v22.23.5 |
| .NET | 10.0.115 |

The image is arm64 (`JAVA_HOME` points at `java-17-openjdk-arm64`) even though the fleet also serves x86 nodes — the container is cross-arch aware, the host is not fixed.

## Limits

**verified** — `/proc/self/limits`:

| Limit | Value |
|---|---|
| Max file size | **1 073 741 824 bytes (1 GiB)** soft *and* hard — from `prlimit --fsize=1073741824` |
| Max stack | 8 MiB |
| Max open files | 25 000 |
| Max processes | 15 637 |
| Max CPU time / address space / resident set | unlimited |

## Identity files

**verified**:

```
/etc/passwd
  root:x:0:0:root:/root:/bin/bash
  JuiceMind:x:1000:1000:JuiceMind User:/root/JuiceMind:/bin/bash
/etc/hosts
  127.0.0.1 localhost
  127.0.0.1 JuiceMind
/etc/sudoers.d/JuiceMind   (mode 0440, owner JuiceMind)
  JuiceMind ALL=(ALL) NOPASSWD:ALL
```

`sudo -n id` therefore does **not** work:

```
sudo: The "no new privileges" flag is set, which prevents sudo from running as root.
```

bubblewrap's `--unshare-all` sets `no_new_privs`, so the NOPASSWD sudoers entry is provisioned but inert. Treat the container as unprivileged uid 1000.

## Network

**verified** — no egress and no DNS:

| Probe | Result |
|---|---|
| `python3 -c "socket.getaddrinfo('example.com',443)"` | `socket.gaierror: [Errno -3] Temporary failure in name resolution` |
| `curl -m 6 -I https://example.com` | `curl: (6) Could not resolve host: example.com` |
| `/etc/resolv.conf` | does not exist |
| `/proc/net/route` | header only — no routes |

`--unshare-all` includes `--unshare-net`; the container has its own empty network namespace. Any script that needs the internet will fail with a name-resolution error, which is easy to misread as "the DNS server is down".

## `/tmp` contents

**verified** in the plain container after a `shell_runner` run:

```
/tmp/cyber_bashrc      the rcfile with the coloured prompt
/tmp/runconf.json      the runner's config (read-only bind)
/tmp/fonts             fontconfig scratch
/tmp/<runHash>/audio_* (graphics only)
```

`/tmp/.X11-unix` and `/tmp/.X1-lock` exist only in the graphics container.

## `runconf.json`

**verified** — one per run, the runner's whole contract with the backend:

```json
{"runHash":"8pKqYX","projectId":"<mangled-id>","filename":"main.py","language":"shell_runner",
 "extraFiles":[],"stdin":null,"executionMode":"interactive","command":null,
 "debugMode":false,"graphicsMode":false}
```

| Field | Notes |
|---|---|
| `runHash` | 6-char id; also the name of the `/unixdir/<runHash>` directory |
| `projectId` | the backend's internal (non-UUID) project id — see gotchas |
| `language`, `filename` | the entry point |
| `extraFiles` | files layered into the run |
| `stdin` | pre-fed stdin (`null` in interactive runs) |
| `executionMode` | `interactive` here; `batch` is the headless mode |
| `command` | shell command to run (null in interactive mode) |
| `debugMode`, `graphicsMode` | flags |
| `batchMode` | present in the runner's schema (see [05-subrunner.md](05-subrunner.md)) but **absent** from this interactive runconf |

## Evidence

**verified** — captured with `tools/gshell.js` (graphics container) and with a `shell_runner` session on the plain `code-runner` host, both on 2026-12-07. The graphics probe script reads `/proc/1/cmdline`, `/proc/self/mountinfo` and `/proc/1/environ`; the plain-container probe does the same over the terminal socket.

**inferred** — that `/mnt/teamsProjects/<id>` is a shared host-side directory (one per project) rather than a copy: the `--bind` is read-write and the mount shows `master:1 - overlay`, i.e. it comes from the host filesystem, not a per-run snapshot. Each container still gets its own container-local `/tmp`, so files written outside the project directory do not persist between runs.

**inferred** — that the 1 GiB fsize limit is what makes large uploads or build outputs fail with `SIGXFSZ` rather than a disk-full error.

## Reproduce

```bash
# graphics container (full desktop + X stack)
export JUICEMIND_TOKEN=<JWT>
export JUICEMIND_IDE_ID=<ideId>
node tools/gshell.js "tr '\0' '\n' < /proc/1/cmdline | head -40" "id" "cat /tmp/runconf.json"
```

```bash
# plain container over the terminal socket
node - <<'EOF'
const WebSocket = require('ws');
const fs = require('fs');
const ideId = '<ideId>', token = '<JWT>';
(async () => {
  const r = await fetch('https://ide.juicemind.com/trpc/codeRun.mintTicket?batch=1', {
    method: 'POST',
    headers: { 'content-type': 'application/json', Authorization: 'Bearer ' + token },
    body: JSON.stringify({ 0: { ideId } }),
  });
  const ticket = (await r.json())[0].result.data.ticket;
  const q = new URLSearchParams({ language: 'shell_runner', filename: 'main.py', projectId: ideId, maximizeWindows: 'true', ticket });
  const ws = new WebSocket('wss://code-runner.juicemind.com/?' + q, { maxPayload: 1 << 24 });
  let out = '';
  ws.on('open', () => {
    ws.send(JSON.stringify({ type: 'TERMINAL_RESIZE', action: 'resize', cols: 220, rows: 80 }));
    const b64 = Buffer.from('tr "\\0" "\\n" < /proc/1/cmdline | head -30; id; cat /tmp/runconf.json', 'utf8').toString('base64');
    setTimeout(() => ws.send(JSON.stringify({ type: 'TERMINAL_DATA', data: `echo ${b64} | base64 -d > /tmp/p.sh; bash /tmp/p.sh 2>&1\n` })), 2500);
  });
  ws.on('message', (d) => { const j = JSON.parse(String(d)); if (j.type === 'TERMINAL_MESSAGE') out += j.message; });
  setTimeout(() => { console.log(out.replace(/\x1b\[[0-9;?]*[a-zA-Z]/g, '')); process.exit(0); }, 15000);
})();
EOF
```

`tools/explore_sandbox.py` is the older, shorter version of the same idea: paste it into `main.py` in the IDE and press Run.

## Gotchas

- **`/root/.fluxbox/init` and `/root/.fluxbox/apps` are read-only bind-mounts.** Writing to them fails with `EROFS` / "Device or resource busy". The workaround is to run fluxbox with a config you own: `fluxbox -rc /tmp/fb/init` (tmpfs). This cost several iterations — see `sandbox-scripts/desktop.py` and the git history of commits `b57bf11` and `b57d209`.
- **The `projectId` in `runconf.json` is not a UUID.** It has the shape `j6d0282b04a0-b0389-405b0-9a0c08-470118b08763d0` (groups of 12-5-5-6-12 hex characters) for `ideId` `6d282b4a-b389-405b-9ac8-470118b8763d`. The characters of the original id appear in order with extra `0`s interleaved, but the transform was never worked out — treat it as an opaque backend id.
- **The `projectId` you send in the WS query string is ignored.** Sending `projectId=TOTALLY-BOGUS-ID` still produced a container bound to the ticket's project.
- **`HOME` is `/root` but the passwd home is `/root/JuiceMind`.** `~` in a shell expands to `/root`, while the project lives at `/root/JuiceMind/project`. Code that writes to `~/something` lands outside the project.
- **No DNS and no routes.** `getaddrinfo` failures are the default, not a symptom.
- **sudo looks available and is not.** The sudoers entry is there; `no_new_privs` blocks it.
- **`--die-with-parent`** means the container dies with the launcher socket. Long sleeps in a run are fine; anything that outlives the WS connection is not.

## Open questions

- The exact relation between `ideId` and the internal `projectId` in `runconf.json` (and between `ideId` and the `projectId` sent on the WS).
- Whether `/mnt/teamsProjects/<id>` is shared across concurrent runs of the same project (it is a bind, so writes are visible to the host; concurrent containers could collide).
- What exactly `/root/runner` contains beyond the runner bundle (`/app/subrunner/dist`).
- Whether the 1 GiB fsize limit applies to a single write or to cumulative output.
- The purpose of `JM_BROKER_SOCKET` vs `JM_MESSAGING_SOCKET` (both point at the same socket today).

## See also

- [05-subrunner.md](05-subrunner.md) — the runner that owns `/tmp/runconf.json`
- [08-graphics.md](08-graphics.md) / [09-graphics-stack.md](09-graphics-stack.md) — the graphics variant of this container
- [10-baseline.md](10-baseline.md) — the plain-container fact sheet
- [11-bench.md](11-bench.md) — CPU/memory sizing of these containers
- [23-fileio-write.md](23-fileio-write.md) — how a file gets into this container
