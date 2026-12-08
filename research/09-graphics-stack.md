# Graphics stack

One-line: the X/VNC/audio processes the platform starts inside a graphics container, and how to drive them from a script.

Why it matters: the graphics host is the only place a GUI exists. Knowing that the platform already runs Xtigervnc, fluxbox, websockify/novnc and a pulseaudio null sink means you do not need an exploit or a display server of your own — you start an X client on `:1` and the platform relays the pixels. It also explains the read-only fluxbox config that cost several iterations.

Observed from inside **our own** graphics container on 2026-12-07.

## The launch sequence

**verified** — the container's `bash -c` bootstrap ends with these background jobs (condensed from the pid-1 command line):

```sh
pulseaudio --start --exit-idle-time=-1 --file=/tmp/audio_<runHash>/pulse/config/default.pa
rm -f /unixdir/<runHash>/audio.sock
(parec --format=s16le --rate=44100 --channels=2 --device=virtual_speaker.monitor --latency-msec=1 --raw \
   | socat -d -d - UNIX-LISTEN:/unixdir/<runHash>/audio.sock,fork,reuseaddr) >/dev/null 2>&1 &

websockify -D --web=/usr/share/novnc/ 6080 localhost:5901 >/dev/null 2>&1 &
tigervncserver -localhost no -SecurityTypes None --I-KNOW-THIS-IS-INSECURE \
   -geometry 1280x728 -xstartup /opt/xstartup -fg :1 >/dev/null 2>&1 &
rm -f /unixdir/<runHash>/vnc.sock
socat -v UNIX-LISTEN:/unixdir/<runHash>/vnc.sock,fork,reuseaddr TCP:localhost:5901,forever >/dev/null 2>&1 &

until /app/utils/x11_ready; do sleep 0.1; done && node /root/runner/subrunner.cjs
```

| Component | Detail |
|---|---|
| X/VNC server | `Xtigervnc` (`tigervncserver`), display `:1`, geometry **1280x728**, `-localhost no` (listens on all container interfaces), `-SecurityTypes None` (no VNC password) |
| Startup script | `-xstartup /opt/xstartup` — a read-only bind of `/app/.vnc/xstartup` |
| novnc | `websockify --web=/usr/share/novnc/ 6080 localhost:5901` — a browser client on port 6080 |
| Unix bridge | `socat UNIX-LISTEN:/unixdir/<runHash>/vnc.sock → TCP:localhost:5901` — the relay the platform's WS `VNC_DATA` channel is fed from |
| Audio | pulseaudio with a **null sink** named `virtual_speaker` plus the native-protocol module; `parec` records the sink's monitor to `/unixdir/<runHash>/audio.sock` |
| Readiness gate | `until /app/utils/x11_ready; do sleep 0.1; done` before the runner starts |
| Window manager | fluxbox (see below) |

## Display and window manager

**verified**:

| Fact | Value |
|---|---|
| `DISPLAY` | `:1` |
| `SDL_VIDEODRIVER` | `x11` |
| `XDG_RUNTIME_DIR` | `/tmp/runtime-JuiceMind` |
| X socket | `/tmp/.X11-unix/X1` plus `/tmp/.X1-lock` |
| WM | `fluxbox -display :1` |
| Tools ro-bound into the image | `Xvfb`, `tigervncserver`, `websockify`, `xdpyinfo`, `ngrok`, `fluxbox`, `vncconfig`, `xsetroot` |

**verified** — fluxbox starts but fails to seed its config, live output from a graphics run:

```
Can't copy from '/etc/X11/fluxbox/keys' to '/root/.fluxbox/keys'.
Can't copy from '/etc/X11/fluxbox/fluxbox.menu-user' to '/root/.fluxbox/menu'.
Can't copy from '/etc/X11/fluxbox/apps' to '/root/.fluxbox/overlay'.
```

because the config directory is bind-mounted read-only:

```
--ro-bind /root/.fluxbox/init        /root/.fluxbox/init
--ro-bind /root/.fluxbox/apps-maximized /root/.fluxbox/apps
```

**Gotcha — you cannot write `/root/.fluxbox/init` or `/root/.fluxbox/apps`.** Writes fail with `EROFS` / "Device or resource busy". Writing your own fluxbox config to the tmpfs (`fluxbox -rc /tmp/fb/init -display :1`) works as a *second* WM, but it fights the platform's fluxbox over the root window and is dangerous: `/opt/xstartup` ends with `wait $FLUXBOX_PID`, so killing any fluxbox takes down the X server, the runner and the VNC stream with it. The desktop that actually ships (`sandbox-scripts/desktop.py`) therefore does **not** run a window manager at all — it uses a Tk override-redirect menubar, which the WM cannot manage. See [24-graphics-desktop.md](24-graphics-desktop.md) for the full recipe and the kiosk config verbatim.

## Driving the desktop

Because the X server, the WM and the VNC relay already exist, the whole workflow is "start an X client":

```sh
DISPLAY=:1 xterm &                 # a window appears on the VNC desktop
DISPLAY=:1 xmessage -bg '#1f2a36' -fg '#d7e0ea' &   # or any other X client
```

**verified** — the image has `xterm`, `xmessage`, `xsetroot`, `xmodmap`, `wmctrl` and `xdotool`, but **not** `xclock`: a menu entry that shells out to it dies with `FileNotFoundError` inside the callback and silently does nothing. Check `which` before shelling out to anything.

**verified** — a python run of `sandbox-scripts/desktop.py` inside the graphics container produced exactly this kind of failure when the display was not ready:

```
xsetroot:  unable to open display ':1'
xterm: Xt error: Can't open display: :1
```

and, in the graphics container, `xdpyinfo` reports `dimensions: 1280x728 pixels (339x193 millimeters)` — matching the RFB ServerInit geometry in [08-graphics.md](08-graphics.md).

## The shell path into the graphics container

`tools/gshell.js` is the tool built for this: it opens a graphics socket with `language=shell_runner`, writes a base64 blob to `/tmp/probe.sh`, and runs it.

```bash
export JUICEMIND_TOKEN=<JWT>
export JUICEMIND_IDE_ID=<ideId>
node tools/gshell.js "echo hello" "DISPLAY=$DISPLAY"
node tools/gshell.js --file script.sh
node tools/gshell.js --multi 3 --file script.sh   # three independent containers
```

Output is printed between `<<<GSHELL_BEGIN>>>` and `<<<GSHELL_END>>>` markers, and a `[vnc N @Xs]` progress line goes to stderr so it does not corrupt captured output.

**verified** — each `--multi` connection gets its own container: distinct `/unixdir/<runHash>` ids and distinct pid 1. Nothing persists between them.

## Evidence

**verified** — every line in the launch sequence was read from inside our own graphics container on 2026-12-07, by writing a probe script into the container over the `shell_runner` socket and running it (`tools/gshell.js --file script.sh`):

```
tr '\0' '\n' < /proc/1/cmdline
pgrep -a -f 'tigervnc|websockify|socat|fluxbox|pulseaudio'
ls -la /tmp/.X11-unix /unixdir
DISPLAY=:1 xdpyinfo | head -5
```

The fluxbox config errors are the platform's own stderr, captured verbatim in the run log of `sandbox-scripts/desktop.py`; the read-only binds behind them were read from the same container's pid-1 command line.

**verified** — `xdpyinfo` reporting `1280x728 pixels` matches the `-geometry 1280x728` launch argument and the RFB ServerInit geometry decoded in [08-graphics.md](08-graphics.md) — three independent sources for the same number.

**verified** — each `tools/gshell.js --multi 3` connection produced a distinct `/unixdir/<runHash>` and a distinct pid 1, so the per-connection isolation claim is observed, not assumed.

**verified** — that fluxbox is started from `/opt/xstartup`: the script was read end to end and contains `fluxbox -display :1 &` followed by `FLUXBOX_PID=$!` and, as its last line, `wait $FLUXBOX_PID`. The full text is in [24-graphics-desktop.md](24-graphics-desktop.md). (This file is read-only, so it was confirmed by reading, not by modifying.)

## Reproduce — inventory the stack

```bash
export JUICEMIND_TOKEN=<JWT> JUICEMIND_IDE_ID=<ideId>
node tools/gshell.js \
  "cat /opt/xstartup" \
  "cat /root/.fluxbox/init" \
  "tr '\0' '\n' < /proc/1/cmdline | grep -iE 'vnc|websockify|socat|fluxbox|pulse'" \
  "pgrep -a -f 'tigervnc|websockify|socat|fluxbox|pulseaudio'" \
  "DISPLAY=:1 xdpyinfo | head -5" \
  "ls -la /tmp/.X11-unix /unixdir"
```

`sandbox-scripts/xterm.py` is the minimal alternative: it starts `Xvfb :1`, `x11vnc -nopw`, and an `xterm`, then sleeps — a self-contained desktop without touching the platform's own VNC server.

## Gotchas

- **The platform's fluxbox config is read-only.** You cannot `echo >> /root/.fluxbox/init` — the writes fail with `EROFS`. Starting a second fluxbox with your own config fights the platform's one over the root window and risks the `wait $FLUXBOX_PID` kill chain; use a Tk override-redirect menubar instead.
- **`/opt/xstartup` is read-only too.** You can read it, not edit it. It ends with `wait $FLUXBOX_PID`, so killing any fluxbox takes the X server, the runner and the VNC stream down with it.
- **`tigervncserver` runs in the foreground** (`-fg`) as a background job of the bootstrap; killing it takes the desktop down with it.
- **The VNC server has no password** (`-SecurityTypes None`) — fine, because the container has no network egress, but do not assume the same holds for a container that does.
- **The audio path is a null sink.** `parec` records the monitor of a *null* sink, so no real audio device is involved; the `audio.sock` carries silence unless the program writes to the sink.
- **You cannot rely on `ss`** — it is not installed in this image; use `grep` on `/proc/net/tcp` (port 5901 = `0x1715`, port 6080 = `0x17C0`).
- **Each connection is a new container.** Build and use your desktop inside one run.
- **The plain `code-runner` host has none of this**: no `DISPLAY`, no `/tmp/.X11-unix`, no VNC processes, `graphicsMode:false`.

## Open questions

- What `/app/utils/x11_ready` actually checks (read-only, not readable as source).
- ~~Whether `/opt/xstartup` starts fluxbox itself~~ — **settled**: it does (`fluxbox -display :1 &`, then `wait $FLUXBOX_PID`).
- Whether the novnc web client on 6080 is reachable from outside the container (no egress, so presumably only the relay reaches it).
- Whether the `ngrok` binary that is ro-bound into the image is used by the platform for an outbound tunnel.
- Whether the audio socket carries anything other than silence.

## See also

- [04-container.md](04-container.md) — the whole sandbox, mounts and env
- [08-graphics.md](08-graphics.md) — the WS channel that carries the RFB stream
- [10-baseline.md](10-baseline.md) — the plain container for contrast
- [12-fileio.md](12-fileio.md) — getting a script into the project the container runs
- [25-nested-desktop.md](25-nested-desktop.md) — running your *own* X server (`:2`) inside that
  stack, with a real XFCE on it
