# A real XFCE desktop inside the JuiceMind container

One-line: how to run a **full XFCE 4.16 session** — window manager, panel, Applications menu,
working terminals — inside the JuiceMind graphics container and see it on the VNC canvas, when the
image has no XFCE, no package manager and no network, and `/usr` is read-only.

Why it matters: [24-graphics-desktop.md](24-graphics-desktop.md) gets a menubar and terminals onto
the canvas with a hand-written Tk window, because the platform's own X server belongs to the
platform: its fluxbox config is a read-only bind and its window manager is a kiosk. A **nested X
server** is the way out — you own the display, so you can run a real desktop environment on it,
and the platform's canvas is then just a window showing your server. That turns "we drew a menu"
into "we have a desktop", including the parts that are hard to fake: window decorations, a taskbar,
a clock, a window list, and an Applications menu that actually launches things.

Observed 2026-12-07 in **our own** sandbox: `play.juicemind.com/sandbox/6d282b4a-…`, project
language `pythonmatplotlib` (graphics path), project id `6d282b4a-b389-405b-9ac8-470118b8763d`.

The deliverable is `sandbox-scripts/xfce.py` (~380 lines) plus the tarball `xfce-debs.tar.gz` it
unpacks. Everything below is what it depends on.

## Why the platform's `:1` cannot be a desktop

**verified** — from the container's pid-1 `bwrap` line (see
[24-graphics-desktop.md](24-graphics-desktop.md#the-kiosk-fluxbox-verbatim) for the full copy):

| Fact | Consequence |
|---|---|
| `--ro-bind /root/.fluxbox/init /root/.fluxbox/init` | the window manager's config is **read-only** — you cannot add a panel or a menu to it |
| `session.screen0.defaultDeco: NONE` | no title bars, no borders, no drag, no resize |
| `--setenv DISPLAY :1` and the X server owned by the platform | the display is **not yours**: kill the window manager and the VNC stream dies with it |
| the platform starts `tigervncserver` → `Xtigervnc :1` → `websockify` | the canvas is a VNC client of `:1`; whatever is on `:1` is what you see |

The Tk menubar in `desktop.py` works because it is a single override-redirect window that needs
nothing from the window manager. But it is not a desktop: no taskbar, no window buttons, no
launcher, and the platform can still kill it at any moment.

**The nested-X escape hatch.** Start your *own* X server on another display, run a real desktop
environment on it, and put one window on `:1` that shows it:

```
Xtigervnc :2 -geometry 1280x728 -SecurityTypes None -rfbport 5902   # your X server
xfwm4 --display :2                                                  # your window manager
xfce4-panel                                                         # your panel (DISPLAY=:2)
vncviewer -display :1 -geometry 1280x728 localhost:5902             # :2 shown as a window on :1
```

Now you own `:2`: your own window manager, your own panel, your own session bus. The platform's
kiosk fluxbox only has to keep one window alive, and it force-maximizes it, so the nested screen
lands **pixel-for-pixel** on the canvas — 1280×728 native, `1440px × 819px` in CSS, scale 1.125.

The cost is one thing: everything you run has to be *installed*, and the sandbox has no `apt`.

## Shipping XFCE without a package manager

**verified** — the container's `/usr` is a read-only bind, there is no network egress, and no
`dpkg`. But `dpkg-deb -x` does not need a package manager: it just unpacks an archive. So:

1. Fetch the Ubuntu **jammy** `.deb` files for XFCE 4.16 and the libraries the image lacks
   (the image is old and thin — no `libxfce4panel`, no `libgarcon`, no `libwnck`, no `libdbusmenu`).
2. Put all 25 of them in one tarball, `xfce-debs.tar.gz`, and ship it **in the project** (the
   project directory is the only thing that survives between runs).
3. At startup, unpack it and `dpkg-deb -x` each deb into `/opt/xfce`, then run the binaries with
   `LD_LIBRARY_PATH=/opt/xfce/usr/lib/x86_64-linux-gnu:/opt/xfce/lib/x86_64-linux-gnu`.

The 25 debs:

```
xfce4-panel  xfwm4  xfconf
libxfce4panel-2.0-4  libxfce4ui-2-0  libxfce4ui-common  libxfce4util7  libxfce4util-common
libgarcon-1-0  libgarcon-gtk3-1-0  libgarcon-common
libexo-2-0  libexo-common  exo-utils
libdbusmenu-glib4  libdbusmenu-gtk3-4  libdbusmenu-jsonloader4
libwnck-3-0  libwnck-3-common
libstartup-notification0  libxcb-util1  libxfixes3  libxpresent1  libxres1
```

**No maintainer scripts run.** `dpkg-deb -x` ignores them, so nothing registers on the system, no
`ldconfig` cache is written and no desktop database is built. Everything the panel needs has to be
pointed at by hand — which is the next section.

## `/usr` is read-only: patch the binaries in place

**verified** — the shipped XFCE binaries have absolute `/usr/...` paths compiled into them, and
`/usr` cannot be written to. There is no `LD_LIBRARY_PATH` trick for a *data* path: the string is
in the binary.

Two binaries need it:

| Binary | Literal | What happens without the patch |
|---|---|---|
| `xfwm4` | `/usr/share/xfwm4/defaults` (`PACKAGE_DATADIR/defaults`) | the WM `exit(1)`s at startup: the file is missing |
| `xfce4-panel` | 8 paths: `panel/plugins` + `panel-plugins` in both the data dir (`/usr/share/xfce4`) and the library dir (`/usr/lib/x86_64-linux-gnu/xfce4`), plus the `migrate` and `wrapper` helpers | the panel comes up with **no plugins at all** — no Applications menu, no clock, no tasklist |

The patch is an in-place rewrite of the string in the ELF's `.rodata`/`.dynstr`:

- the replacement must be **no longer** than the original, and NUL-terminated, or the bytes after
  the string get corrupted and the binary reads past the end;
- **every** copy has to be patched — a second occurrence in `.dynstr` leaves the binary looking in
  the read-only `/usr`;
- a literal that is *merged* with a longer neighbour (sharing its storage) must not be patched, or
  the neighbour is corrupted — so only patch a match that stands alone, NUL on both sides.

That is why the replacements are short: `/usr/lib/x86_64-linux-gnu/xfce4/panel/plugins` (45 bytes)
becomes `/opt/xfce/pl` (12 bytes), and `/usr/share/xfwm4` (15) becomes `/opt/xfwm4` (10). The
leftover bytes are filled with NULs and the file length never changes.

`/opt` is writable in the sandbox (`--bind /mnt/teamsProjects/<pid>/JuiceMind /root/JuiceMind/project`
is the project, `/opt` is tmpfs-ish and writable), so `/opt/xfce` is the prefix everything points at.
The patched panel's plugin directories are then **symlinks** to the unpacked files:

```
/opt/xfce/pl  -> /opt/xfce/usr/lib/x86_64-linux-gnu/xfce4/panel/plugins
/opt/xfce/pd  -> /opt/xfce/usr/share/xfce4/panel/plugins
/opt/xfce/migrate -> /opt/xfce/usr/lib/x86_64-linux-gnu/xfce4/panel/migrate
```

**verified** — the 4.16.3 deb ships `migrate` and `plugins/` under the panel's library dir but
**no `wrapper`**. The wrapper (which used to run a plugin out-of-process) is gone from XFCE; the
`X-XFCE-Internal=TRUE` flag in every plugin descriptor means everything now runs in-process, so the
missing helper is harmless. The literal is still in the binary, which is why the patch count is 8.

## How the panel finds its plugins

**verified** from the deb contents (`xfce4-panel_4.16.3-1_amd64.deb`):

```
/usr/share/xfce4/panel/plugins/*.desktop          <- descriptors, one per plugin
/usr/lib/x86_64-linux-gnu/xfce4/panel/plugins/lib*.so   <- the modules
```

Each descriptor names its module and says whether it runs in-process:

```ini
[Xfce Panel]
Type=X-XFCE-PanelPlugin
Name=Applications Menu
Icon=org.xfce.panel.applicationsmenu
X-XFCE-Module=applicationsmenu
X-XFCE-Internal=TRUE
X-XFCE-API=2.0
```

So `applicationsmenu.desktop` → `libapplicationsmenu.so`. The panel builds that module path from the
library directory it was compiled with — the second literal family in the patch table above. The
data directory is only needed for the descriptors.

## Writing the panel layout without ever running the panel

**verified** — `xfconf` stores one XML file per channel under
`$XDG_CONFIG_HOME/xfce4/xfconf/xfce-perchannel-xml/<channel>.xml`, and the vendor's `default.xml`
for `xfce4-panel` is already in that exact format:

```xml
<channel name="xfce4-panel" version="1.0">
  <property name="configver" type="int" value="2"/>
  <property name="panels" type="array">
    <value type="int" value="1"/>
    <property name="panel-1" type="empty">
      <property name="position" type="string" value="p=12;x=0;y=0"/>
      <property name="length" type="uint" value="100"/>
      <property name="size" type="uint" value="26"/>
      <property name="plugin-ids" type="array">…</property>
    </property>
  </property>
  <property name="plugins" type="empty">
    <property name="plugin-1" type="string" value="applicationsmenu"/>
    …
  </property>
</channel>
```

Because `configver` is `2` — the current format — the panel **never spawns the `migrate` binary**.
The panel's own position enum is worth spelling out, because `p=12` is the only value that puts the
panel at the bottom:

```
0 NONE   1 E     2 NE    3 EC    4 SE
5 W     6 NW    7 WC    8 SW    9 NC
10 SC  11 N    12 S            <- bottom
```

The plugin ids in the profile are the *ids* the panel assigns in order of appearance; the
`plugins` property maps each id to a module name. The five we use are `applicationsmenu`,
`tasklist`, `separator` (expanded, so it pushes the rest to the right), `pager` and `clock`.

`xfconfd` must be running and own `org.xfce.Xfconf` on a **session bus**, or `xfwm4`'s xfconf
proxy is `NULL` and the WM aborts. The bus is not provided, so the script starts its own:

```
dbus-daemon --session --fork --print-address     # then export DBUS_SESSION_BUS_ADDRESS
xfconfd                                        # by its real path: the dbus service file's Exec is absolute
```

## The Applications menu: garcon's rules

**verified** — this is the part that cost the most, because all three rules are counter-intuitive
and the failure is a silent empty menu. Read from upstream XFCE source (garcon 4.16.1).

**1. The filename is built, not scanned for.** garcon does not look for *any* `.menu` file; it
composes one path:

```c
/* garcon-menu.c */
prefix = g_getenv ("XDG_MENU_PREFIX");
relative_filename = g_strconcat ("menus", G_DIR_SEPARATOR_S,
                                 prefix != NULL ? prefix : _GARCON_DEFAULT_MENU_PREFIX,
                                 "applications.menu", NULL);
filename = garcon_config_lookup (relative_filename);
```

`_GARCON_DEFAULT_MENU_PREFIX` is `"xfce-"`, and the vendor file ships as
`/etc/xdg/menus/xfce-applications.menu`. So the file is **`menus/xfce-applications.menu`**.

**2. Only the *config* directories are searched.** Not the data directories:

```c
/* garcon-config.c */
paths[0] = g_build_filename (g_get_user_config_dir (), filename, NULL);   /* $XDG_CONFIG_HOME */
for (n = 1; dirs[n - 1] != NULL; ++n)
  paths[n] = g_build_filename (dirs[n - 1], filename, NULL);             /* $XDG_CONFIG_DIRS */
```

`g_get_system_data_dirs()` never appears. A `.menu` file under `$XDG_DATA_DIRS` is invisible to
garcon.

**3. `.desktop` files are found through `<DefaultAppDirs/>`.** The menu spec has to ask for them:

```xml
<Menu>
  <Name>Applications</Name>
  <DefaultAppDirs/>
  <Include><Category>TerminalEmulator</Category></Include>
  <Include><Category>System</Category></Include>
</Menu>
```

`<DefaultAppDirs/>` expands (`garcon-menu-merger.c`) to every `g_get_system_data_dirs()` entry
plus `g_get_user_data_dir()`, each with `/applications` appended — i.e.
`$XDG_DATA_DIRS/applications`. **Without it, garcon scans no application directory at all** and the
menu is empty even though the file loaded.

**4. `Exec` must be on `PATH`.** The command is split with `g_shell_parse_argv` and the first word
is looked up with `g_find_program_in_path`; if that fails the item is invalid and never appears:

```c
/* garcon-menu-item.c */
if (exec != NULL && g_shell_parse_argv (exec, NULL, &mt, NULL))
  {
    gchar *command = g_find_program_in_path (mt[0]);
    gboolean result = (command != NULL);
```

So `Exec=xterm -bg "#0d1117" …` works (the quotes are handled by the shell-parser), and
`Exec=/opt/xfce/usr/bin/xterm` would too — but a bare `foo` that is not on `PATH` is silently
dropped from the menu.

The two bugs this cost, in order:

| Bug | Symptom | Root cause |
|---|---|---|
| `XDG_MENU_PREFIX="applications"` | `Failed to load the applications menu — File "menus/applicationsapplications.menu" not found` | the prefix is **prepended** to `applications.menu`, not the whole name |
| no `<DefaultAppDirs/>` | menu opens, but empty | no app dir was ever scanned |

The first is loud — garcon raises a dialog with the exact filename it wanted. The second is silent.

## Driving the canvas from the browser

**verified** — the browser side is a single `<canvas>`; the coordinates it reports are *client*
coordinates, the VNC server expects *native* pixels, and the canvas is scaled:

```
canvas.width  = 1280, canvas.height = 728      (the VNC framebuffer)
canvas.style  = 1440px × 819px                 (the CSS size)
getBoundingClientRect() = (0, 41, 1440, 819)
scale = rect.width / canvas.width = 1440 / 1280 = 1.125
```

So a native pixel `(nx, ny)` is at client `(41 + ny × 1.125)`-ish; the panel's Applications button
sits at native `(6…120, 701…727)` — the bottom 26 rows of the screen.

Synthetic events work, and they must be the full set (the RFB client listens for `pointerdown`/`pointerup`
and the toolkit wants `mousedown`/`mouseup`/`click`):

```js
const c = document.querySelectorAll('canvas')[4];   // the graphics canvas
const o = {clientX, clientY, button: 0, buttons: 1, pointerId: 1,
            isPrimary: true, bubbles: true, cancelable: true, pointerType: 'mouse'};
c.dispatchEvent(new PointerEvent('pointermove', o));
c.dispatchEvent(new PointerEvent('pointerdown', o));
c.dispatchEvent(new MouseEvent('mousedown', o));
c.dispatchEvent(new PointerEvent('pointerup', {...o, buttons: 0}));
c.dispatchEvent(new MouseEvent('mouseup',   {...o, buttons: 0}));
c.dispatchEvent(new MouseEvent('click',     {...o, buttons: 0}));
```

Keyboard works the same way, with `keydown`/`keypress`/`keyup` on the canvas.

To find *what* to click, read the canvas back — it has a 2D context, so `getImageData` works and a
row profile of the framebuffer shows exactly which rows are lit:

```js
const d = ctx.getImageData(0, 0, c.width, c.height).data;
// rows 701..727 are the panel; 568..688 is the open menu; text rows 578, 603, 630, 653, 680
```

That is how the menu item positions below were found, rather than by guessing pixels.

## What it looks like

**verified** — the Applications menu, opened from the panel, contains:

```
About JuiceMind      <- ours (xmessage)
Terminal             <- ours (xterm)
UXTerm               <- the image's own /usr/share/applications
Window List          <- ours (xterm -hold -e sh -c "wmctrl -l")
XTerm                <- the image's own /usr/share/applications
```

The two entries we did not write are proof that `<DefaultAppDirs/>` is doing its job: they come
from the image's own `$XDG_DATA_DIRS/applications`.

Launching **Terminal** puts an `xterm` on the nested desktop, decorated by `xfwm4` (shade, minimise,
maximise, close), and the panel's tasklist grows a window button:

```
bash-5.1$ uname -a
Linux JuiceMind 6.18.60 #1 SMP Fri Nov 6 01:00:46 UTC 2026 x86_64 GNU/Linux
```

So the whole chain works: click → garcon menu → `.desktop` → `Exec` → `xterm` spawned on `:2` →
managed by `xfwm4` → rendered on `:2` → relayed by `Xtigervnc :2` → shown by `vncviewer` on `:1` →
RFB → the canvas in the browser.

## Reproduce

```bash
# 1. the tarball of debs has to be in the project
#    (uploaded with POST https://ide.juicemind.com/upload/file?ideId=…&path=/&filename=…)
# 2. the script, as the project's main.py
cp sandbox-scripts/xfce.py .work/xfce-upload.py
node .work/upload.js .work/xfce-upload.py main.py
# 3. the static check, which needs no container
python sandbox-scripts/check_xfce.py
# 4. Run in the browser, then drive the canvas
```

The check is the important part, because three of the bugs above are static mistakes that fail
silently at runtime — the ELF patch corrupting a binary, the menu file landing in the wrong
directory, the spec missing `<DefaultAppDirs/>`:

```console
$ python sandbox-scripts/check_xfce.py
real xfwm4: patched 1 occurrence(s), 424616 bytes
real xfce4-panel: patched 8 occurrence(s), 375768 bytes
ok: xfce.py passes 10 static checks
```

## Gotchas

- **The file that runs is the file-store copy**, not the editor buffer
  ([24-graphics-desktop.md](24-graphics-desktop.md#the-file-that-runs-is-the-file-store-copy-not-the-editor-buffer)).
  Upload with the raw `/upload/file` route *and* write the collab doc, or the next run picks up the
  old code.
- **GLib caches `g_get_system_data_dirs()` and friends on first use**, per process. Set the XDG
  variables *before* the process starts; setting them later in the same process does nothing.
- **`$HOME` is `/root` but the uid is 1000.** `g_get_user_config_dir()` therefore returns
  `$XDG_CONFIG_HOME` only if it is set — and it must be set, because `/root/.config` is not
  writable by uid 1000.
- **The panel writes to `$XDG_CONFIG_HOME`**, so that directory must be writable by uid 1000.
  `/tmp/xfce-config` (tmpfs, mode 0777 by default) is.
- **`dbus-daemon --session --fork --print-address`** prints the address on stdout; the script has to
  put it into `DBUS_SESSION_BUS_ADDRESS` before starting `xfconfd`, or the WM aborts with a NULL
  xfconf proxy.
- **Do not patch a merged string.** Two of the panel's literals are prefixes of others
  (`panel/plugins` inside `panel-plugins`? no — but `panel/plugins` vs the full path); patch only
  matches that stand alone between NULs.
- **The `wrapper` helper does not exist** in XFCE 4.16 — the panel's literal for it is dead code.
  Patch it anyway (it is in the binary) but do not expect a file there.

## Open questions

- **Can the platform's `:1` be used directly?** The fluxbox config is read-only, but `xstartup` runs
  before the runner starts, so a `main.py` that kills fluxbox and starts its own WM would take the
  display down with it when the script exits. The nested server avoids that, but it costs a second
  X server.
- **Full-screen in the nested desktop.** The `:2` screen is 1280×728 and matches the platform's
  `:1` exactly, so the nested desktop is 1:1 — but a *bigger* nested screen would still be scaled
  down by the vncviewer. Running `vncviewer -fullscreen` would need the platform's fluxbox out of
  the way.
- **Real applications.** The menu currently holds three hand-written `.desktop` files. The image
  ships `XTerm` and `UXTerm`; the desktop would be more useful with a file manager, and there is
  no `thunar` in the image — it would have to be shipped in the tarball.
- **Session persistence.** `xfconfd` writes the channel XML back to `$XDG_CONFIG_HOME`; since
  `/tmp` is a tmpfs that is wiped per run, the panel layout is rewritten on every start. Moving the
  store into the project directory would make it persist.

## See also

- [24-graphics-desktop.md](24-graphics-desktop.md) — the Tk menubar desktop, the kiosk fluxbox, and
  the input path this builds on
- [09-graphics-stack.md](09-graphics-stack.md) — the X/VNC/websockify chain the platform starts
- [08-graphics.md](08-graphics.md) — the RFB stream multiplexed into the runner socket
- [04-container.md](04-container.md) — the bwrap sandbox: read-only binds, uid 1000, tmpfs `/tmp`
