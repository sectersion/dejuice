# dejuice

Black-box research on **JuiceMind** — the cloud IDE at `play.juicemind.com` — done entirely from the
outside, against **our own account only**: no credentials from anyone else, no scraping of other
users' data, no modification of the platform.

The goal is a map you can automate against. Today that map covers the HTTP surface, the WebSocket
protocol, the sandbox container, the project file APIs, the concurrency and resource limits of the
fleet — and a **working Linux desktop** running inside the graphics container, visible over the VNC
connection in the browser.

```
research/   26 technical documents, one per subsystem, each marked verified / inferred
lib/        small JS client for the API surface (mint, run, files, pool, shard)
tools/      gshell.js — run shell scripts inside a real JuiceMind container
            upload.js — put a file in the project (store *and* collab doc)
            fetch-debs.sh — build the tarball of Ubuntu debs the desktop needs
            probe-nested-desktop.sh — start the XFCE desktop and check it, headlessly
sandbox-scripts/  code we actually run inside the sandbox (desktop.py, xterm.py, xfce.py)
```

## Scope and rules

- **Own account only.** Every measurement comes from a sandbox we created; nothing here reads or
  modifies another user's project.
- **No token exfiltration.** Bearer tokens and refresh tokens stay in `.work/` (git-ignored) and are
  never printed, committed or pasted into a document.
- **No copied platform source.** The runner's behaviour is described from observation and from the
  observable effects of its messages. `research/05-subrunner.md` deliberately describes behaviour
  instead of reproducing the platform's source, and the file-store / collab documents in
  `research/22-fileio.md` and `research/23-fileio-write.md` describe *protocols*, not code.
- **Everything marked `verified` was observed.** `inferred` means reasoned from evidence but not
  confirmed directly.

## The system in one paragraph

A browser click on **Run code** in `play.juicemind.com/sandbox/<ideId>` turns into a container
running your file. The browser asks `ide.juicemind.com` for a short-lived ticket, opens a
WebSocket to `code-runner.juicemind.com` (or `code-runner-graphics.juicemind.com` for GUI
projects), and from then on the terminal is a JSON-framed WebSocket and the graphics projects get
an RFB/VNC stream multiplexed into the same socket. The runner inside the container is a bubblewrap
sandbox with no network egress; the file that runs is the **file-store** copy of the project, not
the editor buffer. [13-full-system-map.md](research/13-full-system-map.md) is the top-level map.

## Documentation

### Orientation

| Doc | What it answers |
|---|---|
| [00-api-surface.md](research/00-api-surface.md) | Every endpoint we have exercised, with exact method/path/query/body |
| [01-initial-capture.md](research/01-initial-capture.md) | First pass over the web app: hosts, bootstrap requests, browser storage |
| [13-full-system-map.md](research/13-full-system-map.md) | Top-level map: every host, who owns what, click → container |
| [14-auth-flow.md](research/14-auth-flow.md) | Email + password → the token every JuiceMind API accepts |
| [15-api-surface.md](research/15-api-surface.md) | Complete verified endpoint catalogue with error envelopes |
| [16-runner-protocol.md](research/16-runner-protocol.md) | The WebSocket contract with the code runner, both directions |
| [17-frontend-ide.md](research/17-frontend-ide.md) | The sandbox page: what it loads, what it calls, how to instrument it |

### Running code

| Doc | What it answers |
|---|---|
| [02-run-flow.md](research/02-run-flow.md) | The four steps from "Run" to "container executes our file", and the failure modes |
| [03-ws-protocol.md](research/03-ws-protocol.md) | Terminal socket framing, close codes, the quirks that break naive clients |
| [05-subrunner.md](research/05-subrunner.md) | What the in-container runner does, described behaviourally |
| [06-mintticket.md](research/06-mintticket.md) | The one-call credential step: Firebase idToken → runner JWT |
| [10-baseline.md](research/10-baseline.md) | Fact sheet for a *non-graphics* container: what it can and cannot do |
| [24-graphics-desktop.md](research/24-graphics-desktop.md) | **A real desktop over VNC**: the kiosk fluxbox, the Tk menu-activation rule, five silent bugs |
| [25-nested-desktop.md](research/25-nested-desktop.md) | **A real XFCE desktop**: a nested X server, shipping XFCE without a package manager, patching the read-only `/usr`, xfconf's channel format, garcon's menu rules |

### Inside the container

| Doc | What it answers |
|---|---|
| [04-container.md](research/04-container.md) | The bubblewrap sandbox: mounts, identity, limits, what the runner leaves in `/tmp` |
| [07-filesystem.md](research/07-filesystem.md) | How a project's files are stored, versioned and synced |
| [08-graphics.md](research/08-graphics.md) | The extra WS channel carrying the RFB stream; the handshake byte by byte |
| [09-graphics-stack.md](research/09-graphics-stack.md) | The X/VNC/fluxbox/audio processes the platform starts for you |

### Files, capacity, limits

| Doc | What it answers |
|---|---|
| [12-fileio.md](research/12-fileio.md) | Every way to get bytes in and out of a project |
| [22-fileio.md](research/22-fileio.md) | FileIO deep-dive: each route's exact semantics and quirks |
| [23-fileio-write.md](research/23-fileio-write.md) | The one write path that actually changes file content, cracked |
| [11-bench.md](research/11-bench.md) | What one container is worth in CPU and memory |
| [18-concurrent-vms.md](research/18-concurrent-vms.md) | How many containers one account can hold at once, measured |
| [19-fleet-ram.md](research/19-fleet-ram.md) | Per-container memory/CPU budget and the node pools behind them |
| [20-fleet-deepdive.md](research/20-fleet-deepdive.md) | Host identity, container internals, how many hosts back a burst |
| [21-sharding.md](research/21-sharding.md) | Per-project vs per-account throttling; spreading a burst over projects |

## The desktop

`sandbox-scripts/desktop.py` runs as `main.py` in a graphics container and puts a menubar on the
VNC canvas:

```
JuiceMind | Terminal | Display | Windows                       01:56:21
```

Terminal → New terminal opens an xterm; Display → Clock opens a live clock; Windows → Window list
shows the window list in a held terminal; About opens a dialog. The menubar is a Tk
**override-redirect** window, so the platform's kiosk fluxbox cannot maximize, re-decorate or hide
it — and the platform's X server and VNC relay are never touched, because `/opt/xstartup` ends with
`wait $FLUXBOX_PID`: killing the window manager kills the display and the stream with it.

The full recipe, the kiosk config verbatim and the five bugs that stood between "hello world" and
a usable desktop are in [24-graphics-desktop.md](research/24-graphics-desktop.md).

Two of those bugs are static mistakes that fail silently, so there is a check that does not need an
X server:

```console
$ python sandbox-scripts/check_desktop.py
ok: desktop.py passes 3 static checks
```

### A real XFCE, not a drawn one

The menubar above is hand-drawn, because the platform's own display belongs to the platform: its
fluxbox config is a read-only bind and its window manager is a kiosk that owns the VNC stream.
`sandbox-scripts/xfce.py` takes the other road — a **nested X server**:

```
Xtigervnc :2 -geometry 1280x728     our own X server, RFB on 5902
xfwm4 --display :2                  XFCE's window manager
xfce4-panel                         XFCE's panel (Applications menu, tasklist, clock)
vncviewer -display :1 … :5902       the nested desktop, as one window on the platform canvas
```

XFCE 4.16 is shipped **in the project** as 30 Ubuntu debs in one tarball, unpacked with
`dpkg-deb -x` into `/opt/xfce` — there is no package manager and no network in the sandbox. The
binaries have absolute `/usr/...` paths compiled in and `/usr` is read-only, so those literals are
patched in place in the ELF (a replacement may not be longer than the original, and every copy has
to be patched). The panel layout is written straight into xfconf's per-channel XML, and the
Applications menu is a garcon `.menu` spec plus `.desktop` files.

The tarball carries **thunar** as well — the image already has GTK3, so the file manager needs
only four more debs and no ELF patching — and the desktop can open a file manager, run a terminal
and list its own windows:

Two findings from this are worth their own lines, because both fail *silently*:

- **A channel file with a flat property name segfaults `xfconfd`.** xfconf's per-channel XML is a
  tree; the daemon builds a child's path as parent + `"/"` + name, so `<property name="/general/theme">`
  becomes `//general/theme`, `PROP_NAME_IS_VALID` rejects it, and the daemon dereferences the NULL
  it got back. The WM then falls back to its built-in defaults without an error.
- **The compositor owns the root window.** With it on, `xsetroot`'s colour is discarded and the
  desktop is a black void, so `xfwm4` is started with `--compositor=off`.

The result is a desktop that behaves like one — the menu launches an `xterm` on the nested server,
`xfwm4` decorates it with the Daloa theme, the tasklist grows a window button:

![a terminal, opened from the Applications menu and typed into, over VNC](research/img/nested-typed.png)

and the same three clicks open the file manager, with the project directory in it:

![thunar, opened from the Applications menu, over VNC](research/img/nested-filemanager.png)

That screenshot is the browser's own canvas: the Applications button was clicked, the garcon menu
opened, **Terminal** was clicked, and `echo VNCKEY-42` was typed — all through synthetic events on
the VNC canvas. Two things make that possible and both are counter-intuitive: the RFB client
wants the full `pointerdown`/`pointerup` + `mousedown`/`mouseup`/`click` set, and the canvas is a
**1:1 crop** of the framebuffer anchored at the bottom-left, not a scaled copy — so a click at
canvas `(x, y)` is a click at native `(x, y + 316)`.

```console
$ python sandbox-scripts/check_xfce.py
real xfwm4: patched 2 occurrence(s), 424616 bytes
real xfce4-panel: patched 8 occurrence(s), 375768 bytes
ok: xfce.py passes 18 static checks
```

The recipe, the ELF-patching rules, xfconf's channel format and garcon's three counter-intuitive
menu rules are in [25-nested-desktop.md](research/25-nested-desktop.md).

## Running the tooling

```bash
npm install                      # ws, and the few request helpers
export JUICEMIND_TOKEN=<firebase id token>     # see research/14-auth-flow.md
export JUICEMIND_IDE_ID=<your project uuid>

node tools/gshell.js "echo hello" "DISPLAY=$DISPLAY"   # run a shell in a real container
node tools/gshell.js --file probe.sh                   # run a script
node tools/gshell.js --timeout 280000 --file probe.sh  # ... with a longer ceiling
node tools/gshell.js --multi 3 --file probe.sh         # three independent containers
node lib/cli.js run --ideId $JUICEMIND_IDE_ID --lang python
node tools/upload.js sandbox-scripts/xfce.py main.py   # put a file in the project
bash tools/fetch-debs.sh                               # build the tarball of debs
```

`tools/gshell.js` opens a graphics socket, writes a base64 blob to `/tmp/probe.sh` and runs it; the
output is delimited by `<<<GSHELL_BEGIN>>>` / `<<<GSHELL_END>>>`. Each connection gets **its own
container** (verified: distinct `/unixdir/<id>`, distinct pid 1), so nothing persists between runs.
The blob is gzipped before it is base64-encoded, because the tty takes one canonical line of 4096
bytes and silently drops the rest — a longer script arrives truncated and prints nothing.

`tools/upload.js` writes the file store *and* the collab doc — the store is what the runner
executes, the doc is what the IDE reads, and uploading only one of them is why an upload can look
like it did nothing. It never calls `fileOperations.addFile` on a file it just uploaded: that
resets the file to zero bytes, and `/upload/file` creates the doc asynchronously anyway.

`tools/probe-nested-desktop.sh` is a ready-made probe for the XFCE desktop: run it with
`node tools/gshell.js --file tools/probe-nested-desktop.sh` and it starts the desktop, checks the
root pixel, the bus name, the WM's settings and the window list, launches a terminal and the file
manager, and returns a PNG of the nested display as base64.

The token is a Firebase ID token for project `juicemind-a9d9e` and lasts an hour; the refresh
procedure is in [24-graphics-desktop.md](research/24-graphics-desktop.md#refreshing-the-api-token).

## Conventions

- **verified** — directly observed, with the observation described.
- **inferred** — reasoned from evidence; the reasoning is written out.
- Dates are absolute (`2026-12-07`), never "yesterday".
- Command transcripts are quoted verbatim; secrets are redacted.
