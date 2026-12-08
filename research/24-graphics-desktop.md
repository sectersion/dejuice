# A real desktop on the JuiceMind display

One-line: how to put a working Linux menubar, terminals and windows onto the JuiceMind VNC canvas — the locked-down kiosk fluxbox you inherit, the Tk menu-activation rule that silently eats every click, and the five bugs between "hello world" and a usable desktop.

Why it matters: the graphics channel ([08-graphics.md](08-graphics.md)) gives you a real X server with a real window manager, so you do not need an exploit or your own display server. But the platform's window manager is a **kiosk you cannot edit**, and the browser side is a **single `<canvas>`** that you drive with synthetic mouse events. Both facts shape every line of the desktop code. This document is the recipe that finally worked, including the three dead ends that cost the most time.

Observed 2026-12-07 in **our own** sandbox: `play.juicemind.com/sandbox/6d282b4a-…`, project language switched to `pythonmatplotlib` so the graphics path is enabled.

The deliverable is `sandbox-scripts/desktop.py` (Tk menubar, ~150 lines). Everything below is what it depends on.

## What the graphics container actually gives you

**verified** — the container's pid-1 `bwrap` line, abridged to the parts that matter for a desktop:

```
bwrap --unshare-all --new-session --die-with-parent
       --ro-bind /usr/share/fonts /usr/share/fonts
       --ro-bind /app/utils/x11_ready /app/utils/x11_ready
       --ro-bind /app/.vnc/xstartup /opt/xstartup
       --ro-bind-try /usr/bin/fluxbox /usr/bin/fluxbox
       --ro-bind-try /usr/bin/vncconfig /usr/bin/vncconfig
       --ro-bind-try /usr/bin/xsetroot /usr/bin/xsetroot
       --setenv DISPLAY :1 --setenv SDL_VIDEODRIVER x11
       --setenv XDG_RUNTIME_DIR /tmp/runtime-JuiceMind
       --tmpfs /tmp
       --ro-bind /tmp/runconf_<id>.json /tmp/runconf.json
       --bind /mnt/teamsProjects/<pid>/JuiceMind /root/JuiceMind/project
       --ro-bind /app/subrunner/dist /root/runner
       --ro-bind /root/.fluxbox/apps-maximized /root/.fluxbox/apps
       --ro-bind /root/.fluxbox/init        /root/.fluxbox/init
       --hostname JuiceMind
       --chdir /root/JuiceMind/project --uid 1000 --gid 1000
       /bin/bash -c '… pulseaudio … websockify … tigervncserver … until /app/utils/x11_ready; do sleep 0.1; done && node /root/runner/subrunner.cjs'
```

Consequences worth internalising:

| Fact | Consequence |
|---|---|
| `--hostname JuiceMind` | `wmctrl -l` prints `JuiceMind` in the **hostname** column, not the title. A title filter must use the 4th field. |
| `--chdir /root/JuiceMind/project` | the container starts in the project directory, so `main.py` is `./main.py` |
| `--tmpfs /tmp` | `/tmp` is empty and private per run; `/tmp/runconf.json` is the only file in it |
| `--uid 1000 --gid 1000`, `HOME=/root` | you are "JuiceMind" (uid 1000) but `HOME` is root's — `~` and `$HOME` disagree |
| `--ro-bind /root/.fluxbox/init` and `.../apps` | **the fluxbox config is read-only** (see below) |
| `/usr/bin/fluxbox`, `/usr/bin/vncconfig`, `/usr/bin/xsetroot`, `/usr/bin/Xvfb`, `/usr/bin/tigervncserver`, `/usr/bin/websockify`, `/usr/bin/xdpyinfo` are ro-bound into the image | these exist *only* because the platform put them there; `xterm`, `xmessage`, `wmctrl`, `xdotool`, `xsetroot`, `xmodmap`, `python3` come from the base image |
| `until /app/utils/x11_ready` | the runner does not start until X answers — your `main.py` runs *after* X is up |

## The kiosk fluxbox, verbatim

**verified** — `/root/.fluxbox/init` (read-only bind), the lines that actually bite:

```
session.screen0.defaultDeco:      NONE          # no title bar, no borders
session.screen0.fullMaximization:  True
session.screen0.toolbar.visible:   false         # no fluxbox appbar
session.screen0.toolbar.enabled:   false
session.screen0.menuMode:          False
session.screen0.slit.enabled:      false
session.screen0.focusModel:        ClickToFocus
session.screen0.focusLastWindow:   false
session.screen0.focusNewWindows:   true
session.screen0.clickRaises:       false
session.screen0.disableBindings:   true
session.modKey:                    None          # no alt/tab, no window ops
session.menuFile:                  /dev/null
session.keyFile:                   /dev/null
session.styleFile:                 /dev/null
session.screen0.rootCommand:       xsetroot -solid "#ff00ff" -cursor_name none && xmodmap -e "pointer = 1 99 3"
session.appsFile:                  /root/.fluxbox/apps
```

and `/root/.fluxbox/apps` (read-only bind of `apps-maximized`), in full:

```
[app] (name=.*)
  [Position]	{0 0}
  [Maximized] {yes}
[end]
```

Translation into behaviour you will hit:

| Config | What you observe |
|---|---|
| `defaultDeco: NONE` | every managed window is borderless — you cannot drag, close or title it |
| `fullMaximization: True` + apps `[Maximized] {yes}` | **every** managed window is force-maximized to 1280×728 at 0,0. An `xterm` fills the screen; an `xclock` fills the screen; an `xmessage` fills the screen. There is no floating window. |
| `toolbar.visible: false` | there is no taskbar, so nothing tells you what is open |
| `menuFile/keyFile/styleFile: /dev/null` | the fluxbox menu and all keyboard bindings are gone |
| `rootCommand: … xmodmap -e "pointer = 1 99 3"` | the pointer is mapped to button 99 — **the cursor is invisible and unclickable** until you undo it |
| `disableBindings: true`, `modKey: None` | no keyboard window management at all |
| `focusModel: ClickToFocus` | clicking a window gives it focus; it does not raise on click (`clickRaises: false`) |

The pointer mapping is the first thing to undo — without it the mouse appears dead over the canvas:

```python
subprocess.Popen(["xmodmap", "-e", "pointer = 1 2 3"], env=ENV)   # restore buttons 1/2/3
```

(`pointer = 1 99 3` puts button **2** on button 99, i.e. nothing; `1 2 3` is the sane mapping.)

## Why you cannot just start your own window manager

**verified** — `/opt/xstartup` (the read-only bind of `/app/.vnc/xstartup`), in full:

```sh
#!/bin/sh
unset SESSION_MANAGER
unset DBUS_SESSION_BUS_ADDRESS
export DISPLAY=:1
export HOME=/root
export LC_ALL=C
mkdir -p $HOME/.fluxbox
xhost +
if [ -f /app/utils/fluxbox_config.init ]; then
  cp /app/utils/fluxbox_config.init $HOME/.fluxbox/init
fi
fluxbox -display :1 &
FLUXBOX_PID=$!
vncconfig -nowin &
wait $FLUXBOX_PID
```

The last line is the trap: **`wait $FLUXBOX_PID`**. `xstartup` is the child of `tigervncserver`, which is a background job of the bootstrap, which is the child of pid 1. So:

```
kill fluxbox  →  xstartup exits  →  tigervncserver exits  →  the runner's VNC relay dies
                                        ↑                                    ↑
                              the X server and every client         the WS stream you are watching
                              on it die with it
```

That is why the early attempts in this repo (commits `3475f48` → `b57d209`) tried to run a private fluxbox with `fluxbox -rc /tmp/fb/init`: they wanted a WM that would not maximise everything. But a *private* fluxbox on the same `:1` fights the platform's fluxbox over the root window, and any mistake kills the display.

**The rule that follows: never kill the platform's fluxbox, never kill `Xtigervnc`, never start a second WM.** Build the desktop out of X clients that the WM cannot touch.

## The desktop that survives: a Tk override-redirect menubar

An **override-redirect** window is not managed by the window manager at all. fluxbox never sees it: no decoration, no maximize rule, no placement, no focus stealing. That makes it the one thing the kiosk config cannot ruin.

```python
root = tk.Tk()
root.overrideredirect(True)          # the WM never touches us
root.geometry(f"{WIDTH}x{BAR_H}+0+0")
```

Two details that are not obvious:

1. **`_NET_WM_STATE_ABOVE` is ignored for override-redirect windows.** The usual "stay on top" hint does nothing. Use `XRaiseWindow` instead, which is what Tk's `lift()` does on the toplevel:

   ```python
   def keep_on_top():
       for w in [root] + list(OVERLAY):
           try:
               w.lift()
           except Exception:
               pass
       root.after(500, keep_on_top)
   ```

   Polling every 500 ms is crude but it is the only thing that works here: the platform's fluxbox `autoRaise` can re-stack managed windows over you, and a single raise is not permanent.

2. **Tk menu popups are separate override-redirect X windows** (titled `!menuN`). They inherit the same immunity, so a popup is not clipped, maximized or dismissed by the WM.

Everything else on the desktop is an ordinary X client (`xterm`, `xmessage`) that the WM *will* manage — and therefore *will* force-maximize to 1280×728 at 0,0. That is not a bug to fight; it is the kiosk's only real feature. Design around it: terminals fill the screen, and the menubar floats above them.

### The rule that cost the afternoon: post the menu on button **release**

This is the single most important non-obvious fact in this document.

A Tk menu posted from a `<Button-1>` binding **is dismissed by the same button's release**. The sequence is: press → `tk_popup()` maps the menu → release, which is delivered to the *button* (the pointer is over the button, not the menu) → Tk's menu grab sees a release outside the menu → unmaps it.

Net effect over VNC: you click a menu title, the popup appears for the duration of the click, and vanishes before you can move the pointer onto an item. The menu is *impossible* to use, and nothing in the log says why.

**verified** — a probe inside the graphics container (`xdotool` clicks the button, then `xwininfo -id <popup> -stats` reports the popup's map state):

```
########## MODE=press ##########
  menu win 6291475 at 40,39 110x24   Map State: IsUnMapped
########## MODE=release ##########
  menu win 6291475 at 40,39 110x24   Map State: IsViewable
  marker: release
```

`IsUnMapped` for the press variant and `IsViewable` for the release variant: the popup in press mode is already unmapped by the time the probe looks at it. The marker line proves the release variant actually delivered the click to the menu item.

The fix is two bindings, and the `<Button-1>` → `"break"` is not optional — without it the press would post a second menu:

```python
btn.bind("<Button-1>", lambda e: "break")
btn.bind("<ButtonRelease-1>",
         lambda e, m=menu: (m.tk_popup(e.x_root, e.y_root + BAR_H),
                            m.grab_set()))
```

`m.grab_set()` is what makes the popup survive the release: it takes an explicit Tk grab so the pointer can travel into the menu and the item activates on release. `tk_popup()` alone does not grab.

Post at `e.y_root + BAR_H` so the menu appears *below* the bar rather than over it.

## Driving the canvas from the browser

The IDE's display panel is one `<canvas>` plus a custom cursor overlay. There is no DOM per X window; everything is pixels.

**verified** — the canvas has a **1280×728** backing store (matching the VNC geometry) displayed at **636×362** CSS pixels in the browser window used here. So the mapping from canvas coordinates to client coordinates is:

```js
const rect = canvas.getBoundingClientRect();
const clientX = rect.x + (bx / canvas.width)  * rect.width;
const clientY = rect.y + (by / canvas.height) * rect.height;
```

where `bx,by` are 1280×728-space coordinates. Work in canvas space and convert once.

Input has to be synthesised, because DevTools' `click` helper dispatches trusted-ish events that the RFB client ignores in some paths. What works:

```js
const mouse = (bx, by) => { const p = at(bx, by);
  for (const t of ['mousedown','mouseup','click'])
    canvas.dispatchEvent(new MouseEvent(t, {bubbles:true, cancelable:true, view:window,
                                           clientX:p.clientX, clientY:p.clientY, button:0})); };
const key = (ch, code, kc) => { const o = {bubbles:true, cancelable:true, view:window, key:ch, code, keyCode:kc, which:kc};
  for (const t of ['keydown','keypress','keyup']) canvas.dispatchEvent(new KeyboardEvent(t, o)); };
```

Two traps:

- **The run control is a `div`, not a `button`.** `document.querySelectorAll('button')` misses it. Use the ARIA label:

  ```js
  document.querySelector('[aria-label="Stop code"]')  // running
  document.querySelector('[aria-label="Run code"]')   // idle
  ```

  (class `xfLPxG_stopButton`; the class name is minified and will change, the ARIA label is stable.)

- **The pointer is a custom DOM overlay** (`vnc-cursor-active`, `vnc-cursor-overlay`, `vnc-cursor-hide-style` in chunk `4350hh8d7g9c8.js`), drawn over the canvas. It does not affect X input, but it does mean "the cursor is invisible" in the X server is not the same as "no cursor on screen".

### Reading the canvas back

`canvas.toDataURL('image/png')` gives a PNG of the current framebuffer — the cheapest possible verification that something appeared. Save it through the DevTools MCP `filePath` option and decode locally:

```js
const p = img.slice(img.indexOf('base64,') + 7).replace(/[^A-Za-z0-9+/=]/g, '');
fs.writeFileSync('.work/shot.png', Buffer.from(p, 'base64'));
```

Everything in this document that says "**verified** over VNC" was confirmed this way — screenshots of the actual canvas, not of the DOM.

## Turning the display on from the frontend

The IDE only opens the CONSOLE/display panel for projects whose language requires graphics. **verified** in the frontend bundle:

- `requiresGraphics = ei(codingLanguage)`, where the graphics set is `{PythonMatplotlib, PythonCMU}`.
- `updateChosenLanguage` recomputes it when the language picker changes.
- The graphics host and the extra query parameter are chosen from that flag:

  ```
  wss://code-runner-graphics.juicemind.com/?…&enableGraphics=true&ticket=…
  ```

- Pressing **Run code** creates the CONSOLE tab that hosts the display panel. Without a graphics-capable language the tab is never created and there is no canvas to drive.

So the *first* thing to do when the canvas never appears is: switch the project language to `pythonmatplotlib`, **then** press Run. The switch is client-side and persists per project.

## The file that runs is the **file store** copy, not the editor buffer

This one is worth stating loudly, because it silently wasted an hour.

The IDE keeps two copies of a file:

| Copy | API | Who reads it |
|---|---|---|
| collaborative editor document | `collab.getState` / `collab.applyTransforms` | the open editor, live cursors |
| file store | `fileOperations.getFile` / `fileOperations.fetchFileSystem` | **the runner, at run start** |

Editing in the browser updates the collab document. **The run copies the file-store version.** If they diverge, the container runs code that does not match what you see in the editor — with no error anywhere.

The write path that works (own project only) is `collab.applyTransforms` with the document's current `version`:

```js
await POST('fileOperations.addFile',   { ideId, filename, path: '' });
await POST('collab.ensureState',       { ideId, filepath: filename });
const g = await GET('collab.getState',  [{ id: `${ideId}_${filename}` }]);
const item = g.body[0].result.data.teamsFilesItem;
await POST('collab.applyTransforms', {
  ideId, version: item.version,
  operationalTransformsJson: [{ effects: [], clientID: '7',
                                 changes: [[item.editorState.doc.length, ...lines]] }],
  filepath: filename,
});
```

(`addFile` ignores any `content` parameter — it only creates the entry. `collab.ensureState` materialises the document. The `changes` array is a positional splice: `[oldLength, ...newLines]`.)

**verified** — after a successful push, `fileOperations.getFile` reports a bumped `version` and the new content:

```
getFile status 200 version 15
has -fs "11"? true   has -fs 11? false
```

The helper that does this lives in `.work/push.js` (not committed — it holds a live token).

## Tool inventory (verified)

`which` inside the graphics container, 2026-12-07:

| Present | Missing |
|---|---|
| `xterm`, `xmessage`, `xsetroot`, `xmodmap`, `wmctrl`, `xdotool`, `python3`, `bash` | **`xclock`** |

`xclock` is simply not in the image, and there is no package manager with network access to add it. Any menu entry that shells out to `xclock` dies with `FileNotFoundError` inside the Tk callback — Tk prints a traceback to stderr and **the menu item does nothing**, with no visible error on the canvas. Draw the clock in Tk instead.

`xmessage` *is* present, so "About" works — but because the kiosk maximizes every managed window, the About dialog fills the entire 1280×728 screen.

## Five bugs, in the order they bit

Every one of these was a *silent* failure — no exception surfaced in the browser, only a missing pixel.

| # | Symptom | Root cause | Fix |
|---|---|---|---|
| 1 | No terminal appears when clicking "New terminal" | `spawn("xterm", ..., "-fs", 11)` — `subprocess.Popen` requires `str` args, so it raised `TypeError: expected str, bytes or os.PathLike object, not int` inside the Tk callback | `"-fs", "11"` (string) |
| 2 | Fix applied, still the old behaviour | the container ran the **file-store** copy, not the editor's buffer | push via `collab.applyTransforms`, then Stop → Run |
| 3 | Popup flashes and vanishes; items unclickable | menu posted from `<Button-1>` is unmapped by the same button's release | post on `<ButtonRelease-1>`, `<Button-1>` → `"break"`, add `grab_set()` |
| 4 | "Clock" does nothing | `xclock` is not installed | draw the clock as a Tk override-redirect `Toplevel` |
| 5 | "Window list" flashes for a frame | `xterm -e sh -c '…; read'` — the shell's `read` returns EOF immediately, the command exits, the xterm unmaps | `xterm -hold -e sh -c 'wmctrl -l; …'` |

Bug 5's `-hold` deserves a note: `xterm -hold` keeps the window up after the command exits, which is exactly the "run this, show me the output, let me read it" behaviour you want from a menu entry.

### The regression check

Bugs 1 and 3 are both *static* mistakes — an int where a str belongs, a binding on the wrong event — and both are invisible at runtime except as "nothing happened". `sandbox-scripts/check_desktop.py` catches them without needing an X server:

```console
$ python sandbox-scripts/check_desktop.py
ok: desktop.py passes 3 static checks
```

It asserts that no `spawn()`/`Popen()` argument is an int literal, that no `<Button-1>` binding calls `tk_popup` (and that some `<ButtonRelease-1>` binding does), and that every name `MENUS` references exists. Verified to fail on a mutated copy of the file with both bugs reintroduced.

### The final desktop

```
JuiceMind | Terminal | Display | Windows                       01:56:21
```

| Menu | Item | Effect |
|---|---|---|
| JuiceMind | About | `xmessage` dialog (fills the screen — the kiosk maximizes it) |
| JuiceMind | Quit desktop | destroys the Tk root; the container keeps running the process until the runner reaps it |
| Terminal | New terminal | `xterm -bg #0d1117 -fg #c9d1d9 -fa Monospace -fs 11` |
| Display | Clock | Tk override-redirect toplevel, 260×110 at +1000+120, click to dismiss |
| Display | Background: slate / teal / wine | `xsetroot -solid <colour>` |
| Windows | Window list | `xterm -hold -e sh -c 'wmctrl -l; …'` |

## End-to-end verification recipe

The loop that actually works, in order:

1. **Probe the container** without touching the browser (fast, no VNC):

   ```bash
   export JUICEMIND_TOKEN=$(node -e "console.log(require('./.work/live-token.json').token)")
   export JUICEMIND_IDE_ID=<ideId>
   node tools/gshell.js --file .work/probe.sh
   ```

   Each `gshell` connection is a **fresh container** — verified: distinct `/unixdir/<id>` and distinct pid 1 — so a probe tells you what the *image* contains, not what the *current run* contains.

2. **Edit locally**, then **push the file store copy** (`.work/push.js`), then confirm with `fileOperations.getFile` that the version bumped and the new content is there.

3. **Stop → Run** in the browser (the ARIA-label `div`, see above). The container, X server and VNC stream are rebuilt; allow ~20 s for the display to come back.

4. **Capture the canvas** and look at the PNG. Every claim in this document came from a capture.

### Refreshing the API token

The IDE bearer token is a Firebase ID token for project `juicemind-a9d9e` (`iss: https://securetoken.google.com/juicemind-a9d9e`), and it lasts one hour. When it expires, refresh it from the browser session without ever printing it:

- the page's Firebase auth state lives in IndexedDB database `firebaseLocalStorageDb`, object store `keyvaluepairs`, key `firebase:authUser:…`, value `{fbase_key, value}` where `value` is a JSON string containing `stsTokenManager.refreshToken`;
- exchange that refresh token at `https://securetoken.googleapis.com/v1/token?key=<web api key>` with `grant_type=refresh_token`;
- write the result to `.work/live-token.json` as `{token, ideId}`.

Read the IndexedDB value with `getAll()` (not `getAllKeys()`) and remember the value is wrapped in `{fbase_key, value}` in current Firebase versions — the raw user object is one `JSON.parse` deeper.

## Gotchas

- **Never kill fluxbox, `Xtigervnc`, or the X server.** `wait $FLUXBOX_PID` in `/opt/xstartup` turns any of those into "the whole desktop and the WS stream disappear".
- **The WM force-maximizes every managed window** to 1280×728 at 0,0. Floating windows only exist as override-redirect (Tk) windows.
- **Post Tk menus on button release**, or they are unmapped before you can click them.
- **Override-redirect windows ignore `_NET_WM_STATE_ABOVE`**; raise them with `lift()` on a timer.
- **`/root/.fluxbox/init` and `.../apps` are read-only** (`EROFS`); the rest of `/root/.fluxbox/` is writable, so fluxbox's own errors ("Can't copy from /etc/X11/fluxbox/apps to /root/.fluxbox/overlay") are harmless noise.
- **The pointer is mapped to button 99** until you run `xmodmap -e "pointer = 1 2 3"`.
- **The run uses the file-store copy**, not the editor buffer.
- **The graphics flag is client-side**: language must be in `{PythonMatplotlib, PythonCMU}` or there is no canvas.
- **The run control is a `div`** with `aria-label="Run code"` / `"Stop code"`.
- **Canvas coordinates are 1280×728**, CSS size is whatever the layout gives; convert once, at the boundary.
- **`xclock` does not exist** in the image. Check `which` before shelling out to anything from a menu.
- **Each `gshell`/WS connection is its own container** — nothing you start in one probe survives into the next.

## Open questions

- Whether `/app/utils/fluxbox_config.init` (referenced by `/opt/xstartup`, absent from the container) would produce a different init if it were ever present — the ro-bound `init` may or may not be the same file.
- Whether the `focusNewWindows: true` / `focusLastWindow: false` combination is why newly spawned xterms reliably come to the front (observed: a second xterm *did* raise above the first) or whether that is just fluxbox's default stacking.
- Whether a `Toplevel` clock can be dragged — it is override-redirect, so no WM drag exists; it needs its own mouse handlers.
- What `/app/utils/x11_ready` actually checks.
- Whether the audio socket carries anything other than silence (see [09-graphics-stack.md](09-graphics-stack.md)).

## See also

- [08-graphics.md](08-graphics.md) — the WS channel and the RFB handshake
- [09-graphics-stack.md](09-graphics-stack.md) — the X/VNC/fluxbox processes the platform starts
- [04-container.md](04-container.md) — the sandbox shape, mounts and limits
- [12-fileio.md](12-fileio.md) — the file APIs used to push a script into the project
- [17-frontend-ide.md](17-frontend-ide.md) — the IDE frontend, language picker and run flow
- [25-nested-desktop.md](25-nested-desktop.md) — the other road to a desktop: a nested X server and
  a real XFCE, instead of a drawn menubar
- `sandbox-scripts/desktop.py` — the deliverable
