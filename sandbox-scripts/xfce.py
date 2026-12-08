"""XFCE 4.16 running fullscreen inside the JuiceMind graphics container.

The image has no XFCE and no network to fetch it, so we ship it: 30 Ubuntu
debs (xfwm4, xfce4-panel, thunar, and the runtime libraries the image is
missing) as one tarball in the project, extracted to /opt/xfce and run with
LD_LIBRARY_PATH.  Nothing is installed -- dpkg-deb -x just unpacks.

Then the nested-X trick from nested.py shows it on the platform's canvas:

    Xtigervnc :2          our own X server, RFB on 5902
    xfwm4 --display :2    XFCE's window manager
    xfce4-panel           XFCE's panel (the Applications menu)
    vncviewer :1          the nested desktop, as one window on the platform canvas

Three things make this harder than fluxbox:

  * xfwm4 hardcodes PACKAGE_DATADIR/defaults = /usr/share/xfwm4/defaults and
    exits(1) when it is missing, and it looks for its window decorations in
    /usr/share/themes.  /usr is a read-only bind in the sandbox, so we patch
    those literals in the ELF to point at our own prefix.
  * xfce4-panel hardcodes where its plugins live -- descriptors in
    /usr/share/xfce4/panel/plugins, modules in
    /usr/lib/x86_64-linux-gnu/xfce4/panel/plugins -- and spawns
    /usr/lib/x86_64-linux-gnu/xfce4/panel/migrate.  All of those are in the
    read-only /usr, so we patch the literals in place as well.
  * xfconfd must own org.xfce.Xfconf on a session bus, or xfwm4's xfconf proxy
    is NULL and the WM aborts.  We run dbus-daemon ourselves and start
    xfconfd by its real path (the dbus service file's Exec is absolute).

Run it as the project's main.py in a graphics container.
"""
import os
import re
import subprocess
import sys
import time

PREFIX = "/opt/xfce"
LIBDIR = PREFIX + "/usr/lib/x86_64-linux-gnu"
TARBALL = "/root/JuiceMind/project/xfce-debs.tar.gz"
DEFAULTS_SRC = PREFIX + "/usr/share/xfwm4/defaults"
DEFAULTS_DIR = "/opt/xfwm4"          # where the patched binary looks
PANEL_BIN = PREFIX + "/usr/bin/xfce4-panel"
PANEL_LIB = PREFIX + "/pl"           # plugin modules, patched target
PANEL_DATA = PREFIX + "/pd"          # plugin descriptors, patched target
CONFIG_HOME = "/tmp/xfce-config"     # xfconf's per-channel store
NEST_DISPLAY = ":2"
NEST_PORT = 5902
GEOMETRY = "1280x728"
PROBE_TIMEOUT = 20           # seconds a diagnostic command may take
PANEL_H = 27                 # the panel's height in pixels

# The path xfwm4 has baked in, and the one we want.  15 bytes fits in place:
# "/opt/xfwm4\0" is 11 bytes and the leftover becomes a harmless stray string.
OLD_PATH = b"/usr/share/xfwm4"
NEW_PATH = b"/opt/xfwm4\x00"

# xfwm4 also has the themes directory baked in: it looks for its window
# decorations in <themes>/<name>/xfwm4/.  The image's /usr/share/themes
# holds only a GTK theme (Default/gtk-3.0), so xfwm4 finds no decoration
# theme and falls back to the one built into the binary.  Our deb ships the
# real ones (Daloa, Default, Kokodi, Moheli), but /usr is read-only -- so
# patch the literal and point the short path at our copy.
THEME_OLD = b"/usr/share/themes"
THEME_NEW = b"/opt/xfce/th\x00"
THEME_LINK = PREFIX + "/th"

# The window decoration we ask for.  xfwm4 stores it in the xfconf channel
# "xfwm4" under /general/theme (not /theme), and it defaults to "Default",
# which the patched path now resolves to the deb's real theme.  Daloa is the
# nicer one and setting it proves the patched path is the one being read.
THEME = "Daloa"

# xfwm4's own settings channel.  We write it into xfconf's store the same
# way we write the panel's, and for the same reason: asking the running
# xfwm4 for a property races its startup, and it loses.
#
# Two properties matter here:
#
#   /general/theme            the decoration theme, read at startup.
#   /general/use_compositing  off.  With the compositor on, xfwm4 owns the
#                             root window and repaints it, so xsetroot's
#                             colour is discarded and the desktop is a black
#                             void.  We have no xfdesktop to draw a
#                             wallpaper, so the root is ours to paint.
#
# The nesting is not decoration, it is the format.  xfconf's per-channel XML
# is a *tree*: a property name is relative to the property that contains it,
# and the daemon builds the full path by walking down.  So "/general/theme"
# is written as <property name="general"> around <property name="theme">.
#
# Write it flat and the daemon builds "//general/theme", PROP_NAME_IS_VALID
# rejects it, xfconf_proptree_add_property() returns NULL and the daemon
# dereferences it -- xfconfd dies with SIGSEGV while reading the channel.
# That is not a warning, it is a dead configuration daemon: every client
# (xfwm4, the panel) then falls back to its built-in defaults, silently.
XFWm4_PROFILE = """<?xml version="1.0" encoding="UTF-8"?>
<channel name="xfwm4" version="1.0">
  <property name="general" type="empty">
    <property name="theme" type="string" value="%s"/>
    <property name="use_compositing" type="bool" value="false"/>
  </property>
</channel>
""" % THEME

# Where xfce4-panel looks for its plugins.  The panel scans a directory of
# *.desktop descriptors and loads each module from a library directory; both
# are absolute /usr paths in a read-only /usr, so every lookup misses and the
# panel comes up with no plugins at all -- no Applications menu, no clock.
# The replacement has to fit in the bytes the original occupied, hence the
# short /opt/xfce paths.
PANEL_PATHS = [
    (b"/usr/share/xfce4/panel/plugins", b"/opt/xfce/pd"),
    (b"/usr/share/xfce4/panel-plugins", b"/opt/xfce/pdo"),
    (b"/usr/lib/xfce4/panel/plugins", b"/opt/xfce/pl"),
    (b"/usr/lib/xfce4/panel-plugins", b"/opt/xfce/plo"),
    (b"/usr/lib/x86_64-linux-gnu/xfce4/panel/plugins", b"/opt/xfce/pl"),
    (b"/usr/lib/x86_64-linux-gnu/xfce4/panel-plugins", b"/opt/xfce/plo"),
    (b"/usr/lib/x86_64-linux-gnu/xfce4/panel/migrate", b"/opt/xfce/migrate"),
    (b"/usr/lib/x86_64-linux-gnu/xfce4/panel/wrapper", b"/opt/xfce/wrapper"),
]

# The panel's own configuration, written straight into xfconf's per-channel
# store.  configver=2 is the current format, so the panel never spawns the
# migrate binary.  p=12 is the bottom edge (0 none, 1 E, 2 NE, 3 EC, 4 SE,
# 5 W, 6 NW, 7 WC, 8 SW, 9 NC, 10 SC, 11 N, 12 S).
PANEL_PROFILE = """<?xml version="1.0" encoding="UTF-8"?>
<channel name="xfce4-panel" version="1.0">
  <property name="configver" type="int" value="2"/>
  <property name="panels" type="array">
    <value type="int" value="1"/>
    <property name="panel-1" type="empty">
      <property name="position" type="string" value="p=12;x=0;y=0"/>
      <property name="length" type="uint" value="100"/>
      <property name="position-locked" type="bool" value="true"/>
      <property name="icon-size" type="uint" value="16"/>
      <property name="size" type="uint" value="26"/>
      <property name="plugin-ids" type="array">
        <value type="int" value="1"/>
        <value type="int" value="2"/>
        <value type="int" value="3"/>
        <value type="int" value="4"/>
        <value type="int" value="5"/>
      </property>
    </property>
  </property>
  <property name="plugins" type="empty">
    <property name="plugin-1" type="string" value="applicationsmenu"/>
    <property name="plugin-2" type="string" value="tasklist"/>
    <property name="plugin-3" type="string" value="separator">
      <property name="expand" type="bool" value="true"/>
      <property name="style" type="uint" value="0"/>
    </property>
    <property name="plugin-4" type="string" value="pager"/>
    <property name="plugin-5" type="string" value="clock"/>
  </property>
</channel>
"""

# The Applications Menu is a garcon menu tree: it reads a .menu file and the
# .desktop files it points at.  We write both, because the image has no menu
# spec and no applications of its own.
#
# garcon looks for menus/<prefix>applications.menu, where the prefix is
# $XDG_MENU_PREFIX (upstream's default is "xfce-").  It searches the *config*
# dirs only -- $XDG_CONFIG_HOME first, then $XDG_CONFIG_DIRS -- so the file
# goes in CONFIG_HOME/menus/.  <DefaultAppDirs/> is what makes garcon scan
# $XDG_DATA_DIRS/applications for .desktop files; without it the menu loads
# but stays empty.
MENU_PREFIX = "xfce-"
MENU_NAME = MENU_PREFIX + "applications.menu"
MENU_XML = """<?xml version="1.0" encoding="UTF-8"?>
<Menu>
  <Name>Applications</Name>
  <DefaultAppDirs/>
  <Include>
    <Category>TerminalEmulator</Category>
  </Include>
  <Include>
    <Category>System</Category>
  </Include>
</Menu>
"""

APPS = {
    "juicemind-terminal.desktop": (
        "Terminal", "Open a terminal in the nested desktop",
        'xterm -bg "#0d1117" -fg "#c9d1d9" -fa Monospace -fs 11',
        "TerminalEmulator;"),
    "juicemind-windows.desktop": (
        "Window List", "List the windows of the nested desktop",
        'xterm -hold -e sh -c "wmctrl -l"', "System;"),
    "juicemind-about.desktop": (
        "About JuiceMind", "About this nested XFCE desktop",
        'xmessage -bg "#1f2a36" -fg "#d7e0ea" "JuiceMind nested XFCE desktop"',
        "System;"),
}

# The file manager.  The image has GTK3, so thunar runs; the only library it
# needs that the image does not have is libnotify4, which is in the tarball.
#
# Two files out of the deb name paths we cannot use, so we replace both:
#
#   the .desktop file says "Exec=thunar %F", which works only because the
#   panel's PATH has our prefix in it -- true, but an absolute path is one
#   less thing to get wrong.  The icon (org.xfce.thunar) is in the deb.
#   the D-Bus service file says "Exec=/usr/bin/Thunar", and /usr is
#   read-only and has no Thunar in it, so the activation would fail.
THUNAR = PREFIX + "/usr/bin/thunar"

# The clipboard bridge.  The platform's VNC server (Xtigervnc :1) sends the
# CLIPBOARD selection of the display it serves to its RFB clients as a
# ServerCutText message, and the browser's own RFB client turns that into a
# CustomEvent("clipboard") on the RFB object.  The IDE never subscribes to
# that event -- but the client implements it, so the channel exists.
#
# xsel is the only way to own a selection: the image has xdotool (it types
# and clicks) but nothing that can hold a selection, and xclip is not
# installed either.
XSEL = PREFIX + "/usr/bin/xsel"

THUNAR_DESKTOP = """[Desktop Entry]
Type=Application
Name=File Manager
Comment=Browse the filesystem
Exec=%s
Icon=org.xfce.thunar
Terminal=false
Categories=System;Utility;GTK;FileTools;FileManager;
""" % THUNAR
THUNAR_SERVICE = """[D-BUS Service]
Name=org.freedesktop.FileManager1
Exec=%s --gapplication-service
""" % THUNAR

ENV = dict(os.environ)
ENV["LD_LIBRARY_PATH"] = LIBDIR + ":" + PREFIX + "/lib/x86_64-linux-gnu"
ENV["XDG_DATA_DIRS"] = "/usr/share:" + PREFIX + "/usr/share"
ENV["XDG_CONFIG_DIRS"] = "/etc/xdg:" + PREFIX + "/etc/xdg"
ENV["XDG_CONFIG_HOME"] = CONFIG_HOME
ENV["XDG_MENU_PREFIX"] = MENU_PREFIX
ENV["XDG_RUNTIME_DIR"] = "/tmp/runtime-JuiceMind"
ENV["PATH"] = (PREFIX + "/usr/bin:" + LIBDIR + "/xfce4/xfconf:" + ENV["PATH"])


def spawn(*args, **kw):
    """Start a background process, detached, with its output discarded."""
    kw.setdefault("stdout", subprocess.DEVNULL)
    kw.setdefault("stderr", subprocess.DEVNULL)
    return subprocess.Popen(list(args), **kw)


def spawn_env(*args, **kw):
    """Same, but with our own environment (LD_LIBRARY_PATH and friends).

    env= may be passed to override it -- the keyword is set, not added, so
    Popen never sees it twice.
    """
    kw.setdefault("env", ENV)
    kw.setdefault("stdout", subprocess.DEVNULL)
    kw.setdefault("stderr", subprocess.DEVNULL)
    return subprocess.Popen(list(args), **kw)


def wait_for(check, timeout=30.0, interval=0.2):
    """Poll until check() is true. Returns False on timeout."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if check():
            return True
        time.sleep(interval)
    return False


def display_ready(display):
    """True when an X server answers on that display."""
    return subprocess.call(["xdpyinfo", "-display", display],
                           stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL) == 0


def write_text(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as fh:
        fh.write(text)


def unpack_debs():
    """Extract the shipped tarball into /opt/xfce (idempotent)."""
    if os.path.exists(LIBDIR):
        return True
    if not os.path.exists(TARBALL):
        return False
    os.makedirs("/tmp/debs", exist_ok=True)
    subprocess.call(["tar", "xzf", TARBALL, "-C", "/tmp/debs"])
    for name in sorted(os.listdir("/tmp/debs")):
        if name.endswith(".deb"):
            subprocess.call(["dpkg-deb", "-x", "/tmp/debs/" + name, PREFIX])
    return os.path.exists(LIBDIR)


def patch_paths(binary, pairs):
    """Replace baked-in path literals in an ELF, in place.

    Three rules, all of them load-bearing:

      * the replacement may not be longer than the original -- there is no
        room, and anything past the string would be read as part of it;
      * it is NUL-terminated, and the leftover bytes are NUL too, so the
        string ends where it should;
      * it only replaces a literal that stands alone (NUL on both sides).
        A tail-merged string shares its storage with a longer one, and
        patching it would corrupt that one.

    Returns the number of occurrences patched.
    """
    with open(binary, "rb") as fh:
        blob = bytearray(fh.read())
    patched = 0
    for old, new in sorted(pairs, key=lambda pair: -len(pair[0])):
        if len(new) > len(old):
            raise ValueError("replacement for %s does not fit" % old)
        at = blob.find(old)
        while at >= 0:
            alone = (blob[at - 1:at] == b"\0"
                     and blob[at + len(old):at + len(old) + 1] == b"\0")
            if not alone:
                at = blob.find(old, at + 1)
                continue
            blob[at:at + len(old)] = new + b"\0" * (len(old) - len(new))
            patched += 1
            at = blob.find(old, at + len(old))
    with open(binary, "wb") as fh:
        fh.write(bytes(blob))
    return patched


def patch_defaults_path(binary=None, src=None, defaults_dir=None):
    """Point xfwm4's baked-in PACKAGE_DATADIR and themes dir at our prefix.

    Every copy of the string is replaced: a second occurrence (say in
    .dynstr) would leave the WM looking in the read-only /usr.
    Returns the number of occurrences patched.
    """
    binary = binary or PREFIX + "/usr/bin/xfwm4"
    src = src or DEFAULTS_SRC
    defaults_dir = defaults_dir or DEFAULTS_DIR
    patched = patch_paths(binary, [(OLD_PATH, NEW_PATH),
                                   (THEME_OLD, THEME_NEW)])
    os.makedirs(defaults_dir, exist_ok=True)
    with open(src, "rb") as fin, open(defaults_dir + "/defaults", "wb") as fout:
        fout.write(fin.read())
    return patched


def patch_panel_paths(binary=None):
    """Point xfce4-panel's baked plugin paths at our writable prefix."""
    return patch_paths(binary or PANEL_BIN, PANEL_PATHS)


def stage_panel_files():
    """Put the plugin modules, descriptors, migrate and themes where they go."""
    links = [
        (PANEL_LIB, LIBDIR + "/xfce4/panel/plugins"),
        (PANEL_DATA, PREFIX + "/usr/share/xfce4/panel/plugins"),
        (PREFIX + "/migrate", LIBDIR + "/xfce4/panel/migrate"),
        (THEME_LINK, PREFIX + "/usr/share/themes"),
    ]
    for path, target in links:
        if os.path.islink(path) or os.path.exists(path):
            continue
        os.makedirs(os.path.dirname(path), exist_ok=True)
        os.symlink(target, path)


def write_panel_profile(path=None):
    """Install the panel layout into xfconf's per-channel store."""
    path = path or (CONFIG_HOME + "/xfce4/xfconf/xfce-perchannel-xml/"
                    "xfce4-panel.xml")
    write_text(path, PANEL_PROFILE)
    return path


def write_xfwm4_profile(path=None):
    """Install xfwm4's settings into xfconf's per-channel store.

    xfconfd reads a channel's XML out of that directory the first time
    anything asks the channel for a property, so writing the file before
    xfwm4 starts is how we hand it its settings.

    Asking the running WM with xfconf-query does not work: xfwm4 creates
    the channel with its own defaults when it starts, so a -s that lands
    first is overwritten by the WM's startup write.  (We lost an hour to
    that: the theme read back as "Default" no matter what we set.)
    """
    path = path or (CONFIG_HOME + "/xfce4/xfconf/xfce-perchannel-xml/"
                    "xfwm4.xml")
    write_text(path, XFWm4_PROFILE)
    return path


def write_menu():
    """A menu spec and three applications, so the Applications menu is not empty.

    garcon resolves the spec as menus/<XDG_MENU_PREFIX>applications.menu, and
    it looks in the *config* dirs only: $XDG_CONFIG_HOME first, then
    $XDG_CONFIG_DIRS.  So the file goes in CONFIG_HOME/menus/ and, as a
    fallback, in the vendor config dir.  The .desktop files go in
    $XDG_DATA_DIRS/applications, which <DefaultAppDirs/> makes garcon scan.

    ponytail: the second write overwrites the stock XFCE menu that
    libgarcon-common ships, so the desktop has two categories and three
    entries -- add the real categories back when it needs more.
    """
    for base in (CONFIG_HOME, PREFIX + "/etc/xdg"):
        write_text(base + "/menus/" + MENU_NAME, MENU_XML)
    for name, (title, comment, command, categories) in APPS.items():
        write_text(PREFIX + "/usr/share/applications/" + name,
                   "[Desktop Entry]\n"
                   "Type=Application\n"
                   "Name=%s\n"
                   "Comment=%s\n"
                   "Exec=%s\n"
                   "Terminal=false\n"
                   "Categories=%s\n" % (title, comment, command, categories))


def write_thunar():
    """Point the file manager's menu entry and D-Bus service at our copy.

    Both files come out of the deb with absolute paths into the read-only
    /usr, so we replace them with ones that name the copy under /opt/xfce.
    """
    write_text(PREFIX + "/usr/share/applications/thunar.desktop",
               THUNAR_DESKTOP)
    write_text(PREFIX + "/usr/share/dbus-1/services/"
               "org.xfce.Thunar.FileManager1.service", THUNAR_SERVICE)


def start_dbus():
    """A private session bus, so xfconfd can own org.xfce.Xfconf."""
    os.makedirs(ENV["XDG_RUNTIME_DIR"], exist_ok=True)
    os.chmod(ENV["XDG_RUNTIME_DIR"], 0o700)
    out = subprocess.run(["dbus-daemon", "--session", "--fork", "--print-address"],
                         env=ENV, capture_output=True, text=True)
    address = out.stdout.strip()
    if address:
        ENV["DBUS_SESSION_BUS_ADDRESS"] = address
    return address


def dbus_has_name(name):
    """True when the session bus has that name owned.

    A missing dbus-send means we cannot ask the question; we say yes, so
    the boot continues instead of waiting on a check nobody can make.
    """
    try:
        out = subprocess.run(["dbus-send", "--session",
                              "--dest=org.freedesktop.DBus", "--print-reply",
                              "--type=method_call", "/",
                              "org.freedesktop.DBus.ListNames"],
                             env=ENV, capture_output=True, text=True)
    except OSError:
        return True
    return name in out.stdout


def publish_clipboard(text, display=None):
    """Own the platform display's CLIPBOARD selection and put text in it.

    The platform's display is :1, and the browser's canvas is an RFB client
    of it -- so anything that owns :1's CLIPBOARD is forwarded to the browser
    as a ServerCutText message.  The platform's client turns that into a
    CustomEvent("clipboard") on the RFB object; the IDE never subscribes to
    it, but the channel is there and it works.

    xsel -b -i reads the text from stdin and then serves that selection
    until it loses ownership of it.  -n keeps it in the foreground instead
    of forking, so we hold the process and can see when it dies -- which is
    how we know the selection was taken away from us and needs republishing.

    Returns the xsel process, or None if xsel is not installed.
    """
    display = display or os.environ.get("DISPLAY", ":1")
    if not os.path.exists(XSEL):
        return None
    proc = subprocess.Popen([XSEL, "-b", "-i", "-n"],
                            env=dict(ENV, DISPLAY=display),
                            stdin=subprocess.PIPE,
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)
    try:
        proc.stdin.write(text.encode())
        proc.stdin.close()
    except OSError:
        return None
    return proc


def _run(*args):
    """Run a command, return its output as text ("" if it fails)."""
    try:
        proc = subprocess.run(list(args), stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, timeout=PROBE_TIMEOUT)
        return proc.stdout.decode("utf-8", "replace").strip()
    except Exception as exc:                     # noqa: BLE001 - a probe
        return "error: %s" % exc


def screen_size(display):
    """The display's screen size as (w, h), from xdpyinfo."""
    match = re.search(r"dimensions:\s+(\d+)x(\d+)",
                      _run("xdpyinfo", "-display", display))
    if not match:
        return None
    return (int(match.group(1)), int(match.group(2)))


def _avg_pixel(display, x, y, w=1, h=1):
    """The average colour of a crop of a display, as 'r g b'."""
    size = screen_size(display)
    if not size:
        return "no size"
    if not os.path.exists("/usr/bin/ffmpeg"):
        return "no ffmpeg"
    out = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "x11grab",
         "-video_size", "%dx%d" % size, "-i", display, "-frames:v", "1",
         "-vf", "crop=%d:%d:%d:%d,scale=1:1" % (w, h, x, y), "-f", "rawvideo",
         "-pix_fmt", "rgb24", "-"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        timeout=PROBE_TIMEOUT)
    return " ".join(str(b) for b in out.stdout[:3])


def diagnose():
    """Print what the container looks like from the inside.

    The browser's canvas is an RFB client of the platform's display :1; the
    nested desktop lives on :2, one vncviewer window away.  When the canvas
    and the container disagree, this is the measurement that says which side
    is wrong: the panel strip is the panel's own colour when the panel drew.
    """
    platform = os.environ.get("DISPLAY", ":1")
    print("--- what the container sees ---")
    for display in (platform, NEST_DISPLAY):
        size = screen_size(display)
        print("%s %sx%s centre %s | panel strip %s"
              % (display, size[0] if size else "?", size[1] if size else "?",
                 _avg_pixel(display, size[0] // 2, size[1] // 2) if size else "?",
                 _avg_pixel(display, 0, size[1] - PANEL_H, size[0], PANEL_H)
                 if size else "?"))
    for line in _run("xwininfo", "-root", "-tree", "-display",
                     platform).splitlines():
        if "TigerVNC" in line:
            print("vncviewer window: %s" % line.strip())
    print("fluxbox: %s" % _run("grep", "-hE", "rootCommand|fullMaximization|"
                               "defaultDeco", "/root/.fluxbox/init").replace(
                                   "\n", " ; "))
    pointer = [l for l in _run("xmodmap", "-p").splitlines()
               if l.startswith("pointer")]
    print("pointer: %s" % (pointer[0] if pointer else "unknown"))


def viewer_window():
    """The id of the vncviewer window on the platform's display."""
    for line in _run("xwininfo", "-root", "-tree", "-display",
                     os.environ.get("DISPLAY", ":1")).splitlines():
        if '"TigerVNC Viewer"' in line:
            return line.split()[0]
    return None


def window_geometry(wid):
    """The window's size as 'WxH', from xdotool."""
    match = re.search(r"(\d+)x(\d+)",
                      _run("xdotool", "getwindowgeometry", wid))
    if not match:
        return "?"
    return "%sx%s" % (match.group(1), match.group(2))


def fit_to_screen(last):
    """Resize the vncviewer window (and the nested display) to the screen.

    The browser's canvas decides the screen size: noVNC asks the VNC server
    to resize its framebuffer to the canvas, so the platform's display
    shrinks to 795x561 when the IDE's console panel takes half the window.
    The vncviewer window is bigger than that, so the bottom of the nested
    desktop -- where XFCE puts the panel -- falls outside the visible area,
    and the canvas shows nothing but the root colour.

    Resizing the window to the screen makes the viewer resize the nested
    display as well (RemoteResize is on by default), XFCE moves the panel
    to the bottom of the new screen, and the whole desktop is visible again.

    Returns the size it settled on, or `last` if the screen did not change.
    """
    platform = os.environ.get("DISPLAY", ":1")
    size = screen_size(platform)
    if not size or size == last:
        return last
    wid = viewer_window()
    nested = screen_size(NEST_DISPLAY)
    print("fitting to %dx%d: the viewer window was %s, the nested screen %s"
          % (size[0], size[1],
             window_geometry(wid) if wid else "?",
             "%sx%s" % nested if nested else "?"))
    if wid:
        _run("xdotool", "windowsize", wid, str(size[0]), str(size[1]))
        _run("xdotool", "windowmove", wid, "0", "0")
    # Belt and braces: if the viewer did not push the size on to the nested
    # server, ask the nested server directly.
    time.sleep(1)
    if screen_size(NEST_DISPLAY) != size:
        _run("xrandr", "--fb", "%dx%d" % size, "-d", NEST_DISPLAY)
    return size


def main(after_start=None):
    if not unpack_debs():
        print("no deb tarball at %s -- upload xfce-debs.tar.gz first" % TARBALL)
        return 1
    patch_defaults_path()
    print("panel paths patched: %d occurrence(s)" % patch_panel_paths())
    stage_panel_files()
    write_panel_profile()
    write_xfwm4_profile()
    write_menu()
    if os.path.exists(THUNAR):
        write_thunar()

    start_dbus()

    # The daemon has to own org.xfce.Xfconf before xfwm4 asks it for its
    # settings.  libxfconf builds its bus proxy once, at xfconf_init(), and
    # a WM that starts first gets no answer and silently keeps its built-in
    # defaults -- theme "Default", compositor on.  The daemon's own output
    # goes to a log, because a daemon that segfaults while reading a
    # malformed channel file says so only there.
    log = open("/tmp/xfconfd.log", "w")
    spawn_env(LIBDIR + "/xfce4/xfconf/xfconfd", stdout=log, stderr=log)
    log.close()
    if not wait_for(lambda: dbus_has_name("org.xfce.Xfconf"), timeout=15.0):
        print("xfconfd never took org.xfce.Xfconf -- see /tmp/xfconfd.log")

    server = spawn_env("Xtigervnc", NEST_DISPLAY, "-geometry", GEOMETRY,
                       "-SecurityTypes", "None", "-rfbport", str(NEST_PORT))
    if not wait_for(lambda: display_ready(NEST_DISPLAY)):
        print("nested X server on %s never came up" % NEST_DISPLAY)
        server.terminate()
        return 1

    # --compositor=off, not just the setting in the channel file: the flag
    # is read straight from the command line, so the root colour sticks
    # even when xfconf is unreachable.  With the compositor on, xfwm4 takes
    # the root window and repaints it, and xsetroot's colour is gone.
    wm = spawn_env(PREFIX + "/usr/bin/xfwm4", "--display", NEST_DISPLAY,
                   "--compositor=off")
    if not wait_for(lambda: wm.poll() is None, timeout=5.0):
        print("xfwm4 died -- check that xfconfd owns org.xfce.Xfconf")
        return 1

    # Paint the root window, or the desktop is a black void behind the
    # windows.  xsetroot is in the image; the nested display has no
    # wallpaper daemon of its own.
    spawn_env("xsetroot", "-solid", "#2b3648",
              env=dict(ENV, DISPLAY=NEST_DISPLAY))

    panel_env = dict(ENV, DISPLAY=NEST_DISPLAY)
    spawn_env(PANEL_BIN, env=panel_env)

    # The nested desktop as one window on the platform's display.  The kiosk
    # fluxbox on :1 force-maximizes it, so it fills the canvas exactly.
    viewer = spawn_env("vncviewer", "-display", os.environ.get("DISPLAY", ":1"),
                       "-geometry", GEOMETRY, "localhost:%d" % NEST_PORT)

    print("XFCE up: xfwm4 + xfce4-panel on %s, vncviewer on :1 (pid %d)"
          % (NEST_DISPLAY, viewer.pid))
    print("the panel's Applications menu launches programs inside the desktop")

    # The clipboard, published to the platform display so the browser's VNC
    # client sees it.  TigerVNC's vncviewer forwards cut text both ways
    # between :1 and :2, so this also lands on the nested desktop.
    clipboard_text = "JuiceMind XFCE nested desktop is up on %s" % NEST_DISPLAY
    clipboard = publish_clipboard(clipboard_text)
    if clipboard is not None:
        print("clipboard: published to %s (the browser sees it as a "
              "clipboard event)" % os.environ.get("DISPLAY", ":1"))
    else:
        print("clipboard: xsel is not installed -- no clipboard channel")

    if after_start is not None:
        after_start()

    # The window has just mapped and the panel needs a moment to paint
    # itself; measure after that, not before.
    time.sleep(5)
    size = fit_to_screen(None)
    print("nested desktop fitted to the %sx%s screen" % size if size
          else "could not read the screen size")
    diagnose()

    try:
        while True:
            time.sleep(1)
            size = fit_to_screen(size)
            # xsel exits when it loses the CLIPBOARD selection -- another
            # app took it, or the browser's RFB client sent a cut text of
            # its own.  Republish so the browser always has something.
            if clipboard is not None and clipboard.poll() is not None:
                clipboard = publish_clipboard(clipboard_text)
    except KeyboardInterrupt:
        pass
    finally:
        for proc in (viewer, wm, server):
            try:
                proc.terminate()
            except OSError:
                pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
