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

The deliverable is `sandbox-scripts/xfce.py` (~500 lines) plus the tarball `xfce-debs.tar.gz` it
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
lands **pixel-for-pixel** on the canvas — 1280×728 native, `1440px × 819px` in CSS, scale 1.125,
when the canvas is big enough to hold it (see "driving the canvas" for what happens when it is
not).

The cost is one thing: everything you run has to be *installed*, and the sandbox has no `apt`.

## Shipping XFCE without a package manager

**verified** — the container's `/usr` is a read-only bind, there is no network egress, and no
`dpkg`. But `dpkg-deb -x` does not need a package manager: it just unpacks an archive. So:

1. Fetch the Ubuntu **jammy** `.deb` files for XFCE 4.16 and the libraries the image lacks
   (the image is old and thin — no `libxfce4panel`, no `libgarcon`, no `libwnck`, no `libdbusmenu`).
2. Put all 30 of them in one tarball, `xfce-debs.tar.gz`, and ship it **in the project** (the
   project directory is the only thing that survives between runs).
3. At startup, unpack it and `dpkg-deb -x` each deb into `/opt/xfce`, then run the binaries with
   `LD_LIBRARY_PATH=/opt/xfce/usr/lib/x86_64-linux-gnu:/opt/xfce/lib/x86_64-linux-gnu`.

The 30 debs:

```
xfce4-panel  xfwm4  xfconf
libxfce4panel-2.0-4  libxfce4ui-2-0  libxfce4ui-common  libxfce4util7  libxfce4util-common
libgarcon-1-0  libgarcon-gtk3-1-0  libgarcon-common
libexo-2-0  libexo-common  exo-utils
libdbusmenu-glib4  libdbusmenu-gtk3-4  libdbusmenu-jsonloader4
libwnck-3-0  libwnck-3-common
libstartup-notification0  libxcb-util1  libxfixes3  libxpresent1  libxres1
thunar  thunar-data  libthunarx-3-0  libnotify4
xsel
```

`xsel` is the odd one out: it is a program, not a library, and it is the only one that has a job
outside the desktop — it is how a selection is *published* to the browser (see "the clipboard"
below).

`tools/fetch-debs.sh` rebuilds that tarball from a clone: it reads the pool paths out of the
Ubuntu package indexes, downloads only the debs that are missing, and tars the result. Nothing in
the tarball is hand-picked from a browser download — the paths come from the index, so a rebuild
is reproducible.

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

## The channel file is a tree, and a flat one kills the daemon

**verified** — this is the bug that cost the most, because nothing says it happened.

`xfwm4` 4.16.1 does **not** use GSettings. It talks to `libxfconf` directly, on the channel named
`xfwm4`, and composes each property path at runtime:

```c
/* xfwm4 src_settings.c */
gchar *path = g_strconcat ("/general/", rc[i].option, NULL);
```

So the two settings we need are `/general/theme` and `/general/use_compositing`. The first version
of our channel file wrote them flat:

```xml
<channel name="xfwm4" version="1.0">
  <property name="/general/theme" type="string" value="Daloa"/>
  <property name="/general/use_compositing" type="bool" value="false"/>
</channel>
```

That is not a formatting nicety. xfconf's per-channel XML is a **tree**, and the daemon builds a
child's path from its parent's:

```c
/* xfconfd xfconfd_xfconf-backend-perchannel-xml.c */
g_strlcpy(fullpath, state->cur_path, MAX_PROP_PATH);
g_strlcat(fullpath, "/", MAX_PROP_PATH);
g_strlcat(fullpath, name, MAX_PROP_PATH);
```

`cur_path` is `""` at the top level, so the flat name gives `//general/theme`. And then:

```c
#define PROP_NAME_IS_VALID(name) \
    ( (name) && (name)[0] == '/' && (name)[1] != 0 && !strstr((name), "//") )

static GNode *
xfconf_proptree_add_property (GNode *proptree, const gchar *name, ...)
{
    ...
    g_return_val_if_fail (PROP_NAME_IS_VALID (name), NULL);
```

The path contains `//`, so the check fails, the function returns `NULL` — and the caller
dereferences it:

```c
GNode *pnode = xfconf_proptree_add_property (state->channel->properties, fullpath, ...);
prop = pnode->data;                  /* pnode is NULL */
```

**`xfconfd` dies with SIGSEGV while reading the channel file.** Nothing says so out loud: the
daemon was spawned with its output going to `/dev/null`, and when it dies the *clients* do not
report an error either — libxfconf's proxy is `NULL`, so `xfwm4` quietly falls back to its
built-in defaults and carries on. The only symptoms are that the theme reads back as `Default`
and that the compositor stays on.

The fix is to write the file the way the daemon's **own writer** writes it — nested:

```xml
<?xml version="1.0" encoding="UTF-8"?>

<channel name="xfwm4" version="1.0">
  <property name="general" type="empty">
    <property name="theme" type="string" value="Daloa"/>
    <property name="use_compositing" type="bool" value="false"/>
  </property>
</channel>
```

`general` is a *branch* (`type="empty"`) and `theme` is relative to it, so the path the daemon
builds is `/general/theme` — valid. `check_xfce.py` now rebuilds the paths the daemon would build
and asserts `PROP_NAME_IS_VALID` on each of them, for both channels we write.

**verified** — in the container, with the nested file:

```
$ xfconf-query -c xfwm4 -p /general/theme
Daloa
$ xfconf-query -c xfwm4 -p /general/use_compositing
false
```

and the file on disk afterwards is the daemon's own rewrite — our two properties *plus* every
default `xfwm4` has, in one tree, which is the proof that the daemon read ours and merged them:

```xml
<channel name="xfwm4" version="1.0">
  <property name="general" type="empty">
    <property name="theme" type="string" value="Daloa"/>
    <property name="use_compositing" type="bool" value="false"/>
    <property name="activate_action" type="string" value="bring"/>
    …
```

## The compositor owns the root window

**verified** — with the compositor on, the desktop behind the windows is a black void.

`xfwm4` starts the compositor from `main.c`, and the compositor is the only thing that repaints the
root window:

```c
/* xfwm4 main.c */
display_info->enable_compositor = compositor;      /* --compositor=on|off */
...
if (display_info->enable_compositor)
    init_compositor_screen ();                       /* -> compositorManageScreen() */
```

`compositorManageScreen()` takes the root window and repaints it, discarding the colour `xsetroot`
set. With the compositor off, the root keeps the colour:

```
$ DISPLAY=:2 ffmpeg -hide_banner -loglevel error -f x11grab -video_size 1280x728 \
      -i :2 -frames:v 1 -vf "crop=1:1:640:300" -f rawvideo -pix_fmt rgb24 - | od -An -tu1
  43  54  72                       # #2b3648 -- the colour xsetroot was given
```

There are two ways to turn it off, and the script uses both on purpose:

- `--compositor=off` on the command line — read straight from argv, so it holds **even when xfconf
  is unreachable**;
- `/general/use_compositing=false` in the channel file — what the WM's own settings say.

## xfconfd has to own the bus name before the WM asks

**verified** — libxfconf builds its D-Bus proxy **once**, in `xfconf_init()`:

```c
/* libxfconf xfconf.c */
proxy = g_dbus_proxy_new_sync (connection, ..., "org.xfce.Xfconf", ...);
```

If the daemon is not on the bus yet, that proxy is `NULL` and stays `NULL` — there is no retry, no
reconnect, no error. The WM starts, asks for its settings, gets nothing, and keeps its compiled-in
defaults. So the script waits for the name before it starts the WM:

```
$ dbus-send --session --dest=org.freedesktop.DBus --print-reply \
      --type=method_call / org.freedesktop.DBus.ListNames | grep xfconf
      string "org.xfce.Xfconf"
```

and it keeps `xfconfd`'s output in `/tmp/xfconfd.log` instead of `/dev/null`, because a daemon that
segfaults while reading a malformed channel file says so **only there**.

## Where the decoration theme comes from

**verified** — `xfwm4` does not look in `/usr/share/themes` directly. libxfce4util keeps a list of
theme directories and joins each entry with `<name>/xfwm4/themerc`:

```c
/* libxfce4util xfce-resource.c */
xfce_resource_push_path (XFCE_RESOURCE_THEMES, DATADIR "/themes");
...
xfce_resource_lookup (XFCE_RESOURCE_THEMES, theme, "xfwm4/themerc", …);
```

The list contains `<XDG_DATA_DIRS entry>/themes` for every entry, and the ELF-patched literal
(`/opt/xfce/th`). With `XDG_DATA_DIRS=/usr/share:/opt/xfce/usr/share` the deb's own theme is
reachable without the patch at all:

```
/opt/xfce/usr/share/themes/Daloa/xfwm4/themerc
/opt/xfce/usr/share/themes/Daloa/xfwm4/{close,menu,maximize,minimize,shade,stick,title}-*.png
```

The theme we ask for has to be one the deb actually ships, or `xfwm4` falls back to the decoration
built into the binary — which is why `check_xfce.py` reads the deb's file list and fails if
`Daloa` is missing.

## Verifying it without a browser

**verified** — the whole desktop can be checked headlessly, which is much faster than driving the
canvas. Two tricks:

**Sample the root pixel.** `ffmpeg` can grab an X display and crop one pixel out of it:

```sh
DISPLAY=:2 ffmpeg -hide_banner -loglevel error -f x11grab -video_size 1280x728 \
    -i :2 -frames:v 1 -vf "crop=1:1:640:300" -f rawvideo -pix_fmt rgb24 - | od -An -tu1
#  43  54  72
```

**Screenshot the display.** Same grabber, to a PNG. `base64 -w0` prints it, and the bytes come
back through the runner's terminal output, so the image ends up on this side without a file API:

```sh
DISPLAY=:2 ffmpeg -hide_banner -loglevel error -f x11grab -video_size 1280x728 \
    -i :2 -frames:v 1 -y /tmp/shot.png
base64 -w0 /tmp/shot.png
```

**The container is per connection.** Every WebSocket to the runner gets its own container
(verified: distinct `/unixdir/<id>`, distinct pid 1), so `/opt/xfce`, `/tmp/xfce-config` and the
whole nested display are gone between runs. Only the *project* directory survives. A probe
therefore has to start the desktop and test it **in the same script** — a second run finds no
`/opt/xfce` and no display `:2` at all.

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

## A file manager: thunar

**verified** — the open question at the end of this document was "real applications": the menu held
three hand-written `.desktop` files and a terminal. Now it holds a file manager.

Thunar is the natural choice, because **the image already has GTK3**. The runtime libraries it
needs — `libgtk-3.so.0.2404.29`, atk, gdk-pixbuf, gudev, cairo, pango, gsettings, and a compiled
mime database (`/usr/share/mime/magic`, `globs2`, `packages/freedesktop.org.xml`) — are all present
in the image. So thunar needs only four new debs:

```
thunar  thunar-data  libthunarx-3-0  libnotify4
```

`libnotify4` is the odd one out: everything else thunar links against is already in the image, and
`libnotify.so.4` is the single library that was missing. Shipping `libice6`, `libsm6`,
`shared-mime-info` or `desktop-file-utils` as well would have been the easy way; checking the
`NEEDED` entries of every binary against what the image actually has is the way that does not add
four megabytes of dead weight.

**No ELF patching is needed for thunar.** The other binaries needed it because they had absolute
`/usr/...` data paths compiled in. Thunar has none: the whole UI is in a **GResource** compiled
into the binary, and `libthunarx`'s plugin-directory literals can be left alone because no plugins
are shipped with it.

Two files out of the debs name paths that cannot work, so they are **replaced**:

| File | What it says | Why it cannot be used |
|---|---|---|
| `thunar.desktop` | `Exec=thunar %F` | works only because the panel's `PATH` happens to contain `/opt/xfce/usr/bin` — one less thing to get wrong with an absolute path |
| `org.xfce.Thunar.FileManager1.service` | `Exec=/usr/bin/Thunar` | `/usr` is read-only and has no `Thunar` in it, so the D-Bus activation would fail |

Both are rewritten to name the copy under `/opt/xfce`:

```
Exec=/opt/xfce/usr/bin/thunar
Exec=/opt/xfce/usr/bin/thunar --gapplication-service
```

The `.desktop` also has to be *findable by garcon*, which means its `Categories` must intersect the
menu spec's categories — and intersect them **exactly once**, because garcon lists an item once per
matching category. `System;Utility;GTK;FileTools;FileManager;` against a spec that includes
`System` matches once and appears once. `check_xfce.py` asserts that, because the failure mode is
either an empty menu or a duplicated entry.

**verified in the container** — every library thunar links against resolves (`ldd` reports no
`not found`), the window comes up on `:2` showing the project directory, and the panel's tasklist
grows a button for it:

```
$ wmctrl -l
0x00400003 -1 JuiceMind xfce4-panel
0x0060000c  0 JuiceMind xterm
0x00800007  0 JuiceMind project        <- thunar, titled after the directory it opened
```

The only thing in thunar's log is a thumbnailer warning, which is expected and harmless:

```
ThunarThumbnailer: Failed to retrieve supported types: GDBus.Error:org.freedesktop.DBus.Error.ServiceUnknown:
  The name org.freedesktop.thumbnails.Thumbnailer1 was not provided by any .service files
```

There is no thumbnailer service in the image, and there is nothing to thumbnail.

![thunar and an xterm on the nested desktop](img/nested-thunar.png)

## Driving the canvas from the browser

**verified** — the sandbox page holds **five** canvases: four are the plain runner's terminal
screens, the fifth is the graphics runner's RFB framebuffer.

```js
[...document.querySelectorAll('canvas')].map(c => [c.width, c.height, c.getBoundingClientRect()])
// [784, 396] x4   <- the four plain-runner terminals
// [799, 412]      <- the graphics canvas, rect (800, 559, 799, 412)
```

The graphics canvas is **not** a scaled copy of the 1280×728 framebuffer — it is a **1:1 crop** of
it, anchored at the **bottom-left**. Proof, by comparing the headless native screenshot with the
browser's own canvas, pixel for pixel:

| landmark | native `:2` (1280×728) | browser canvas (799×412) |
|---|---|---|
| panel's top row | 701 | 385 |
| xterm's right border column | 733 | 733 |
| colour at that border | `(22,46,74)` | `(22,46,74)` |

Same column, and the same pixel **316 rows further up**: `native_y = canvas_y + 316`,
`native_x = canvas_x`. The rule is `sx = 0`, `sy = framebuffer_h - canvas_h` — anchored
bottom-left. A canvas as big as the framebuffer (1280×728, which is what the page used at first:
CSS `1440px × 819px`, scale 1.125) therefore shows *all* of it, and a smaller one shows a window
into the bottom-left corner.

So a canvas pixel becomes a click at:

```js
const r = canvas.getBoundingClientRect();
const clientX = r.left + canvasX;
const clientY = r.top  + canvasY;
```

Synthetic events work, and they must be the full set (the RFB client listens for `pointerdown`/`pointerup`
and the toolkit wants `mousedown`/`mouseup`/`click`):

```js
const c = [...document.querySelectorAll('canvas')].pop();   // the graphics canvas
const o = {clientX, clientY, button: 0, buttons: 1, pointerId: 1,
            isPrimary: true, bubbles: true, cancelable: true, pointerType: 'mouse'};
c.dispatchEvent(new PointerEvent('pointermove', o));
c.dispatchEvent(new PointerEvent('pointerdown', o));
c.dispatchEvent(new MouseEvent('mousedown', o));
c.dispatchEvent(new PointerEvent('pointerup', {...o, buttons: 0}));
c.dispatchEvent(new MouseEvent('mouseup',   {...o, buttons: 0}));
c.dispatchEvent(new MouseEvent('click',     {...o, buttons: 0}));
```

Keyboard works the same way, with `keydown`/`keypress`/`keyup` on the canvas — **verified**, see
"the menu works over the wire" below.

To find *what* to click, read the canvas back — it has a 2D context, so `getImageData` works and a
row profile of the framebuffer shows exactly which rows are lit:

```js
const d = ctx.getImageData(0, 0, c.width, c.height).data;
// canvas rows 385..411 are the panel; 250..383 is the open menu;
// the five menu labels are on canvas rows 262, 287, 314, 337, 364
// (native 578, 603, 630, 653, 680)
```

That is how the menu item positions below were found, rather than by guessing pixels.

## What it looks like

**verified** — the Applications menu, opened from the panel, contains:

```
About JuiceMind      <- ours (xmessage)
Bulk Rename          <- thunar-data's own .desktop
File Manager         <- ours (thunar)
Terminal             <- ours (xterm)
UXTerm               <- the image's own /usr/share/applications
Window List          <- ours (xterm -hold -e sh -c "wmctrl -l")
XTerm                <- the image's own /usr/share/applications
```

The two entries we did not write are proof that `<DefaultAppDirs/>` is doing its job: they come
from the image's own `$XDG_DATA_DIRS/applications`. **Bulk Rename** is the third: the `thunar` deb
ships `thunar-bulk-rename.desktop`, and the tarball unpacks it into
`$XDG_DATA_DIRS/applications`. It is in the menu because its `Exec` is `thunar --bulk-rename %F` —
garcon looks up the *first word* on the panel's `PATH`, and that is our copy of `thunar`.

Launching **Terminal** puts an `xterm` on the nested desktop, decorated by `xfwm4` (shade, minimise,
maximise, close), and the panel's tasklist grows a window button:

```
bash-5.1$ uname -a
Linux JuiceMind 6.18.60 #1 SMP Fri Nov 6 01:00:46 UTC 2026 x86_64 GNU/Linux
```

So the whole chain works: click → garcon menu → `.desktop` → `Exec` → `xterm` spawned on `:2` →
managed by `xfwm4` → rendered on `:2` → relayed by `Xtigervnc :2` → shown by `vncviewer` on `:1` →
RFB → the canvas in the browser.

**verified** — a headless screenshot of the nested display, taken with `ffmpeg` while an `xterm` is
open on it. The window carries the **Daloa** decorations (the theme the channel file asks for),
the panel below carries the Applications menu, the tasklist button for the `xterm`, the pager and
the clock, and the root window is `#2b3648` rather than black:

![the nested desktop, captured headlessly from :2](img/nested-native.png)

```
+---------------------------------------------------------------+
| +---------------- xterm ----------------+                     |
| |bash-5.1$                              |                     |
| |                                       |   #2b3648           |
| +---------------------------------------+                     |
| +---------------------------------------------------------------+
| Applications | xterm            | tasklist | pager | Tue 8 Dec  |
+---------------------------------------------------------------+
```

and the window list confirms that `xfwm4` is the one managing them:

```
$ wmctrl -l
0x00400003 -1 JuiceMind xfce4-panel
0x0060000c  0 JuiceMind xterm
```

## The menu works over the wire

**verified** — the point of all of the above is that a *human* can use it. Driven from the browser's
own console with synthetic events on the graphics canvas, the whole thing works end to end.

**1. Click "Applications" on the panel.** The button's label sits on canvas rows 386..410, columns
6..98, so the click is at canvas `(52, 398)` → client `(852, 957)`.

![the Applications menu open over VNC](img/nested-menu.png)

The menu is garcon's, with the five entries listed above — including the two that came from the
image's own `/usr/share/applications`.

**2. Click "Terminal".** Its label is on canvas rows 287..297, so the click is at canvas
`(35, 291)` → client `(835, 850)`.

![an xterm opened from the menu](img/nested-terminal.png)

An `xterm` opens **on the nested display**, decorated by `xfwm4` (the Daloa title bar with the
shade/minimise/maximise/close buttons), and the panel's tasklist grows a second button for it.
Nothing about this was faked: the menu item ran a `.desktop` file, which spawned `xterm` on `:2`.

**3. Type into it.** `keydown`/`keypress`/`keyup` on the canvas, and the shell answers:

![a command typed over VNC](img/nested-typed.png)

```
bash-5.1$ echo VNCKEY-42
VNCKEY-42
bash-5.1$
```

So the chain is closed in both directions: **canvas → RFB → Xtigervnc `:2` → xfwm4 → xterm → bash**
for input, and **bash → xterm → xfwm4 → `:2` → Xtigervnc → websockify → RFB → canvas** for output.

## The file manager works over the wire too

**verified** — the same three clicks, with thunar in the picture.

**1. Click "Applications"** on the panel, at canvas `(52, 398)` → client `(852, 957)`. The menu
opens with seven entries, and two of them are not ours:

![the Applications menu, with File Manager in it](img/nested-menu-thunar.png)

```
About JuiceMind
Bulk Rename
File Manager
Terminal
UXTerm
Window List
XTerm
```

**2. Click "File Manager".** Its label is on canvas row 268, so the click is at canvas `(48, 268)`
→ client `(848, 827)`.

**3. A file manager opens on the nested desktop**, with the Daloa decorations, showing the project
directory — `main.py`, `nested.py`, `xfce.py`, `xfce-debs.tar.gz` — and the panel's tasklist grows a
button for it:

![thunar, opened from the menu, over VNC](img/nested-filemanager.png)

Nothing was faked and nothing was typed: the click went to the platform's own canvas, the RFB
client turned it into an X event on `:1`, `vncviewer` forwarded it to `:2`, `xfwm4` gave it to
garcon's menu, garcon read `thunar.desktop`, and the file manager that appeared is the one from
the tarball.

## The clipboard: what the platform's VNC server does with cut text

**verified** — `ps -eo pid,args` inside the graphics container shows the platform's whole stack:

```
28  /usr/bin/perl /usr/bin/tigervncserver -localhost no -SecurityTypes None --I-KNOW-THIS-IS-INSECURE -geometry 1280x728 -xstartup /opt/xstartup -fg :1
45  /usr/bin/Xtigervnc :1 -localhost=0 -desktop JuiceMind:1 (JuiceMind) -rfbport 5901 -SecurityTypes None -auth /root/.Xauthority -geometry 1280x728 -depth 24
31  socat -v UNIX-LISTEN:/unixdir/<id>/vnc.sock,fork,reuseaddr TCP:localhost:5901,forever
23  socat -d -d - UNIX-LISTEN:/unixdir/<id>/audio.sock,fork,reuseaddr
52  /usr/bin/python3 /usr/bin/websockify -D --web=/usr/share/novnc/ 6080 localhost:5901
46  /bin/sh /opt/xstartup
```

An X server on `:1` (RFB on 5901), a socat bridge from a unix socket in `/unixdir` to that port, an
audio socket, and noVNC's websockify. `<id>` changes every run, because every run is a new
container.

### The canvas is an RFB client of that X server

Every RFB client of the X server is one TCP connection to 5901, and every peer of that port is a
process in the container, so **the peer list is the client list**. `/proc/net/tcp` gives the socket
inodes and `/proc/<pid>/fd` gives the processes that hold them:

```
the clients that were there before we started:
  from port 33862  pid 35  socat -v UNIX-LISTEN:/unixdir/nPV1K7/vnc.sock,fork,reuseaddr
```

One client, and it is the platform's own bridge — so **the browser's canvas is a client of the
same X server the code runs on**. It is not a second display, and it is not a screenshot: the
canvas is a live RFB client of `:1`, which is why clicking on it types into `:1`.

### The RFB stream rides the runner's WebSocket

The canvas is fed over the code-runner socket, multiplexed with the program's stdout:

```
{"type":"VNC_DATA","data":"<base64 of RFB bytes>"}
{"type":"TERMINAL_MESSAGE","message":"<stdout>"}
```

The chunking is arbitrary — a marker can straddle two frames — so the bytes have to be concatenated
before you search them. The first bytes of a connection are the server's version string,
`RFB 003.008\n`, then the security types, the SecurityResult and the ServerInit (1280×728, desktop
name `JuiceMind:1 (JuiceMind)`), and then the framebuffer updates.

### The server does send cut text

The X server sends cut text when the CLIPBOARD (or PRIMARY) selection **changes**. Take a selection
with xsel and watch two raw RFB clients:

```
=== owning :1's clipboard with 'CLIP-TEST-1' ===
  raw client 1 got 19 bytes, marker present: True
  raw client 2 got 19 bytes, marker present: True
```

19 bytes = 1 (message type 3, ServerCutText) + 3 (padding) + 4 (length: 11) + 11 (the text). The
same happened for PRIMARY. So the legacy cut-text path works, on the platform's own X server, with
the platform's own X server's selection.

### Which form the browser gets

The platform's RFB client is noVNC-shaped and implements **both** clipboard paths (from the
platform's own chunk):

```js
// legacy: a ServerCutText with a positive length
let t = this._sock.rQshiftStr(e);
if (this._viewOnly) return !0;
this.dispatchEvent(new CustomEvent("clipboard", {detail: {text: t}}))

// extended: a ServerCutText with a negative length
//   0x01000000 caps   -> say what we can do
//   0x08000000 notify -> the clipboard changed
//   0x10000000 provide -> here is the text, deflated
tL.messages.extendedClipboardRequest(this._sock, [1])
```

and it announces what it can do:

```js
tL.messages.extendedClipboardCaps(this._sock,
  [0x1000000, 0x2000000, 0x4000000, 0x8000000, 0x10000000],
  {extendedClipboardFormatText: 0})
```

Those five are TigerVNC's `clipboardTypes.h` values: Caps, Request, Peek, Notify, Provide. The
browser's client offers **all five**, and the one size it sends after them is `0`.

### Running the browser's side of the exchange by hand

The browser's client is not merely *like* the platform's client — we can be it.
`sandbox-scripts/diag-extclip.py` speaks the extended clipboard with the same bytes the platform's
JavaScript sends, and against the same `:1`:

```
=== what the legacy client gets ===
  18 bytes: b'\x03\x00\x00\x00\x00\x00\x00\nCLIP-EXT-1'
  the marker is in there: True

=== what the browser's client gets ===
  extended caps, flags 0x1f000001
    the server's sizes: [0]
  extended notify, flags 0x08000001
    -> sent the browser's request
  extended provide, flags 0x10000001
    payload head: 10000001789c626060e076f6f10cd0758d08d13564000000
    deflated payload: 23 bytes
    text: 'CLIP-EXT-1\x00'
```

So the browser's leg is three messages, not one:

| step | who | bytes |
|---|---|---|
| caps | client → server | `06 00 00 00 ff ff ff f8` + `1f 00 00 01` + `00 00 00 00` |
| caps | server → client | `03 00 00 00 f8 ff ff ff` + `1f 00 00 01` + `00 00 00 00` |
| notify | server → client | `03 00 00 00 fc ff ff ff` + `08 00 00 01` |
| request | client → server | `06 00 00 00 fc ff ff ff` + `02 00 00 01` |
| provide | server → client | `03 00 00 00 e5 ff ff ff` + `10 00 00 01` + a zlib stream |

Reading the caps message: the message type is 6 (ClientCutText) or 3 (ServerCutText), three pad
bytes, and then a **signed** length. A negative length means "extended", and the payload starts
with the same 4-byte flags word the actions are read from — the actions are the **top byte**, the
formats are the **low** ones. `1f` is all five actions at once; the server's own caps answer
mirrors the client's, down to the size of `0`.

**The size of 0 is the interesting part.** Upstream `common/rfb/CConnection.cxx` reads a size of 0
as *notify only*: the peer may announce that the clipboard changed, but must not push the text
unsolicited. The browser's client sends `{extendedClipboardFormatText: 0}`, so the server does not
push. Upstream `common/rfb/SConnection.cxx`, `announceClipboard()`, only attempts an unsolicited
transfer when the size limit the **client** advertised is greater than zero; otherwise it falls
through to `writeClipboardNotify(clipboardUTF8)`. So the server sends a **notify**, the browser
replies with a **request**, and only then does the server send the **provide**. The earlier
reading of TigerVNC's rule — "the text goes out unsolicited to any client with Provide" — is true
of the *capability* but not of the *limit*: the capability says the client can take the data, the
limit says how much, and `0` means "ask me first".

So the two observers in the probe differ by design, and both behaviours are accounted for:

| client | capabilities | what the server sends |
|---|---|---|
| our raw client | none — plain RFB 3.8 | the **legacy** ServerCutText, with the text in it |
| the platform's browser client | Caps, Request, Peek, Notify, Provide, size 0 | an **extended notify**, then a **deflated provide** once it asks |

That also explains the odd result that TigerVNC's own `vncviewer` showed nothing: the vncviewer
speaks the extended clipboard, and in TigerVNC it is **`vncconfig`**, not the vncviewer, that puts
the text on your local X clipboard — and `vncconfig` was not running. "The viewer's clipboard is
empty" is therefore not evidence that the server withheld anything.

### Two details that bite when you decode this yourself

- **The provide payload is zlib-deflated, and the stream is flushed rather than finished.**
  `zlib.decompress()` fails on it with `Error -5 while decompressing data: incomplete or truncated
  stream`; a `zlib.decompressobj()` hands back what it has. The browser's pako does the same, which
  is why the platform's client can read it and a strict zlib call cannot. The inflated bytes are
  `[u32 length][text][NUL]`, and the length counts the terminator (10 for `CLIP-EXT-1`).
- **A selection is announced on change, not on request.** A clipboard published before the
  browser's client is connected is never announced; the owner has to re-take the selection.
  `xfce.py` re-publishes when `xsel` exits (it exits when it loses the selection), but it does not
  re-announce on a timer.

### What is not closed yet

We have not watched the **platform's own** browser client do that exchange — the sessions we
instrumented had the IDE's display component unmounted, so the browser's RFB client never sent its
version string and the stream stopped after `RFB 003.008\n` — the first frame arrives, the
handshake does not continue.

What we have closed is the protocol: the bytes above are the platform's client's bytes, and the
server answers them exactly as it answers the platform's. The remaining gap is only that the
platform's JavaScript is not the one driving them.

## Reproduce

```bash
export JUICEMIND_TOKEN=<firebase id token>        # see research/14-auth-flow.md
export JUICEMIND_IDE_ID=<your project uuid>

# 1. build the tarball of debs (30 of them, from the Ubuntu package index)
bash tools/fetch-debs.sh                          # -> .work/xfce-debs.tar.gz
# 2. put it in the project
node tools/upload.js .work/xfce-debs.tar.gz xfce-debs.tar.gz
# 3. the script, as the project's main.py
node tools/upload.js sandbox-scripts/xfce.py main.py
# 4. the static check, which needs no container
python sandbox-scripts/check_xfce.py
# 5. the clipboard probe, which speaks the extended clipboard with the same
#    bytes the platform's browser client sends -- so what it prints is the
#    browser's view of the server's clipboard
node tools/upload.js sandbox-scripts/diag-extclip.py main.py
# 6. Run in the browser, then drive the canvas:
#    click the Applications button, click Terminal, type into the xterm
#    (the click coordinates are in "the menu works over the wire" above)
```

`tools/upload.js` writes **twice** on purpose: the file store (what the runner reads) and the
collab doc (what the IDE and `fileOperations.getFile` read). Uploading only the store is why an
upload can look like it did nothing while the old code keeps running.

The check is the important part, because four of the bugs above are static mistakes that fail
silently at runtime — the ELF patch corrupting a binary, the menu file landing in the wrong
directory, the spec missing `<DefaultAppDirs/>`, and the channel file naming its properties
flat:

```console
$ python sandbox-scripts/check_xfce.py
real xfwm4: patched 2 occurrence(s), 424616 bytes
real xfce4-panel: patched 8 occurrence(s), 375768 bytes
ok: xfce.py passes 18 static checks
```

To check the runtime behaviour without a browser, run the probe: it starts the desktop and tests
it **in the same script** (the container is per connection — see above):

```bash
node tools/gshell.js --file tools/probe-nested-desktop.sh
```

The probe takes longer than a one-liner (it waits for the root pixel, then launches a terminal and
the file manager), so the default 90-second ceiling is not enough — `--timeout 280000` raises it.

which prints the root pixel, the bus name, the WM's own settings, the window list before and
after a terminal is launched, and ends with a base64 PNG of the nested display:

```
root pixel:  43 54 72  (43 54 72 = #2b3648, not black)
wm pid=210
cfg=/tmp/xfce-config
=== who owns the xfconf bus name? ===
"org.xfce.Xfconf"
=== what the WM thinks its settings are ===
Daloa
false
=== the window list ===
0x00400003 -1 JuiceMind xfce4-panel
=== launch a terminal from the desktop ===
0x00400003 -1 JuiceMind xfce4-panel
0x0060000c  0 JuiceMind xterm
=== launch the file manager from the desktop ===
0x00400003 -1 JuiceMind xfce4-panel
0x0060000c  0 JuiceMind xterm
0x00800007  0 JuiceMind project
```

The probe borrows the window manager's environment (`/proc/<pid>/environ`) to get the
`LD_LIBRARY_PATH`, the session bus address and the XDG settings the script gave it — without
those, `xfconf-query` cannot even load `libxfconf`, and the bus query answers for the
platform's bus instead of ours.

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
- **A channel file with a flat property name segfaults `xfconfd`**, and the client falls back to
  its defaults *without an error*. Nest the properties, and check the paths against
  `PROP_NAME_IS_VALID` before shipping them.
- **`/dev/null` hides a dead daemon.** `xfconfd` is spawned with its output going somewhere; keep
  it in a file, or the SIGSEGV that killed it was invisible.
- **The bus name has to be there before the WM starts.** libxfconf's proxy is created once, with no
  retry, so a WM that starts first keeps its built-in defaults for good.
- **Each runner connection is a fresh container.** `/opt/xfce`, the display and
  `$XDG_CONFIG_HOME` do not survive between runs; only the project directory does.
- **The graphics canvas is a 1:1 crop, not a scale.** It renders the framebuffer anchored at the
  bottom-left (`sy = H - canvas_h`), so a canvas smaller than 1280×728 shows only part of the
  desktop — and a click at canvas `(x, y)` is a click at native `(x, y + 316)`. Add the canvas's
  `getBoundingClientRect()` offset to get client coordinates.
- **The tty takes one canonical line of 4096 bytes.** `tools/gshell.js` sends the script as a single
  base64 line; past 4096 bytes the extra input is *dropped*, so the line is truncated, base64
  decodes to half a script, and bash runs it and prints nothing at all. gzip before base64.
- **`fileOperations.addFile` on an existing name empties the file.** `/upload/file` creates the
  collab doc *asynchronously*, so a doc that is "missing" right after an upload usually means "not
  created yet" — calling `addFile` then resets the file to 0 bytes. The tarball arrived as 0 bytes
  this way. Poll for the doc; never `addFile` a file you just uploaded.

## Open questions

- **Can the platform's `:1` be used directly?** The fluxbox config is read-only, but `xstartup` runs
  before the runner starts, so a `main.py` that kills fluxbox and starts its own WM would take the
  display down with it when the script exits. The nested server avoids that, but it costs a second
  X server.
- **Full-screen in the nested desktop.** The `:2` screen is 1280×728 and matches the platform's
  `:1` exactly, so the nested desktop is 1:1 — but a *bigger* nested screen would still be scaled
  down by the vncviewer. Running `vncviewer -fullscreen` would need the platform's fluxbox out of
  the way.
- ~~**Real applications.**~~ **Done.** The menu holds three hand-written `.desktop` files, the
  image's own `XTerm` and `UXTerm`, and a **File Manager** — thunar, shipped in the tarball with
  the four debs it needs. See "A file manager: thunar".
- **Session persistence.** `xfconfd` writes the channel XML back to `$XDG_CONFIG_HOME`; since
  `/tmp` is a tmpfs that is wiped per run, the panel layout is rewritten on every start. Moving the
  store into the project directory would make it persist.

## See also

- [24-graphics-desktop.md](24-graphics-desktop.md) — the Tk menubar desktop, the kiosk fluxbox, and
  the input path this builds on
- [09-graphics-stack.md](09-graphics-stack.md) — the X/VNC/websockify chain the platform starts
- [08-graphics.md](08-graphics.md) — the RFB stream multiplexed into the runner socket
- [04-container.md](04-container.md) — the bwrap sandbox: read-only binds, uid 1000, tmpfs `/tmp`
