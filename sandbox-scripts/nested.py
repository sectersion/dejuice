"""A real window-manager desktop, fullscreen, inside the graphics container.

The platform hands us Xtigervnc on :1 plus a *kiosk* fluxbox whose config is
read-only, so :1 can only ever be a chrome-less, force-maximized desktop --
exactly what the platform wants and not what a desktop is.

So we run a second X server and put our own WM on it, then show that on :1:

    Xtigervnc :2          our own X server, RFB on 5902
    fluxbox -display :2   our own WM, our own config (toolbar, menus, windows)
    vncviewer :1          the nested desktop, as one window on the platform canvas

A VNC client is an ordinary X client, so the nested desktop lands on the
platform's canvas and the browser streams it like any other window. Everything
we spawn is already in the image -- no downloads, no package manager.

Run it as the project's main.py in a graphics container; the browser's canvas
shows the nested desktop and its root menu launches things inside it.
"""
import os
import subprocess
import sys
import time

FB_DIR = "/tmp/fb2"
NEST_DISPLAY = ":2"
NEST_PORT = 5902
GEOMETRY = "1280x728"
STYLE = "/usr/share/fluxbox/styles/BlueFlux"
BG, FG = "#31363b", "#d7e0ea"
ROOT_BG = "#1d3557"

# Our own fluxbox config. The platform's is a kiosk (no toolbar, no decorations,
# every window force-maximized); this is the same WM with a normal desktop.
INIT = """session.screen0.toolbar.visible: true
session.screen0.toolbar.tools: rootmenu workspace clock systemtray iconbar windowlist
session.screen0.toolbar.placement: BottomCenter
session.screen0.toolbar.size: 32
session.screen0.workspaces: 1
session.screen0.defaultDeco: NORMAL
session.screen0.fullMaximization: false
session.screen0.windowPlacement: CascadePlacement
session.screen0.focusModel: ClickToFocus
session.screen0.focusLastWindow: true
session.screen0.focusNewWindows: true
session.screen0.clickRaises: true
session.screen0.edgeSnapThreshold: 0
session.screen0.titlebar: true
session.screen0.rootCommand: xsetroot -solid "%(bg)s"
session.menuFile: /tmp/fb2/menu
session.keysFile: /tmp/fb2/keys
session.styleFile: %(style)s
""" % {"bg": BG, "style": STYLE}

# Fluxbox takes the keys file as a replacement, not an addition: an empty one
# would also drop the built-in "right-click the desktop -> root menu" binding.
# `rootmenu` is the toolbar button, `Mouse3` is the same menu from the desktop.
KEYS = """Mouse3 :RootMenu
Alt+F1 :rootmenu
F1 :rootmenu
"""

MENU = """[begin] (JuiceMind)
  [exec] (New terminal) {xterm -bg "%(bg)s" -fg "%(fg)s"}
  [exec] (Python REPL) {xterm -bg "%(bg)s" -fg "%(fg)s" -e python3}
  [exec] (Window list) {xterm -hold -e sh -c "wmctrl -l; echo; echo --- done ---"}
  [submenu] (Display)
    [exec] (About) {xmessage -bg "%(bg)s" -fg "%(fg)s" "JuiceMind nested desktop"}
  [exec] (Close nested desktop) {pkill -f 'vncviewer.*5902'}
[end]
""" % {"bg": BG, "fg": FG}

# The banner lives in a file, not in the command line: the text contains an
# apostrophe, and an apostrophe inside the shell command closes the quote it
# sits in -- `sh` then dies with "Unterminated quoted string" and xterm takes
# the window down with it. A file has no quoting rules.
BANNER = """JuiceMind nested desktop
a second X server (:2) with our own fluxbox on it,
shown on the platform's :1 through vncviewer.

"""


def spawn(*args, **kw):
    """Start a background process, detached, with its output discarded."""
    kw.setdefault("stdout", subprocess.DEVNULL)
    kw.setdefault("stderr", subprocess.DEVNULL)
    return subprocess.Popen(list(args), **kw)


def spawn_on(display, *args):
    """Same, but the child talks to a specific X display.

    xsetroot is not an Xt program, so it has no -display flag: it only reads
    the DISPLAY environment variable.
    """
    env = dict(os.environ, DISPLAY=display)
    return subprocess.Popen(list(args), stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, env=env)


def wait_for(check, timeout=25.0, interval=0.2):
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


def port_open(port):
    """True when something is listening on a TCP port (no `ss` in this image)."""
    hexport = "%04X" % port
    try:
        with open("/proc/net/tcp") as fh:
            for line in fh.readlines()[1:]:
                cols = line.split()
                if cols[1].endswith(":" + hexport) and cols[3] == "0A":  # 0A = LISTEN
                    return True
    except OSError:
        pass
    return False


def write_fluxbox_config():
    os.makedirs(FB_DIR, exist_ok=True)
    with open(os.path.join(FB_DIR, "init"), "w") as fh:
        fh.write(INIT)
    with open(os.path.join(FB_DIR, "menu"), "w") as fh:
        fh.write(MENU)
    with open(os.path.join(FB_DIR, "banner"), "w") as fh:
        fh.write(BANNER)
    with open(os.path.join(FB_DIR, "keys"), "w") as fh:
        fh.write(KEYS)


def main():
    write_fluxbox_config()

    server = spawn("Xtigervnc", NEST_DISPLAY, "-geometry", GEOMETRY,
                   "-SecurityTypes", "None", "-rfbport", str(NEST_PORT))
    if not wait_for(lambda: display_ready(NEST_DISPLAY)):
        print("nested X server on %s never came up" % NEST_DISPLAY)
        server.terminate()
        return 1

    wm = spawn("fluxbox", "-rc", os.path.join(FB_DIR, "init"),
               "-display", NEST_DISPLAY)
    if not wait_for(lambda: port_open(NEST_PORT)):
        print("nested VNC port %d never opened" % NEST_PORT)
        return 1

    # The theme's background image is not in the image, so the nested root
    # paints black and the canvas looks empty. Paint it ourselves.
    spawn_on(NEST_DISPLAY, "xsetroot", "-solid", ROOT_BG)

    # The nested desktop as one window on the platform's display. The kiosk
    # fluxbox on :1 force-maximizes it, so it fills the canvas exactly.
    viewer = spawn("vncviewer", "-display", os.environ.get("DISPLAY", ":1"),
                   "-geometry", GEOMETRY, "localhost:%d" % NEST_PORT)

    # One window inside the nested desktop, so the canvas shows a desktop
    # rather than an empty background. `cat` the banner instead of inlining it:
    # see BANNER for why the text may not sit in the command line.
    spawn_on(NEST_DISPLAY, "xterm", "-bg", BG, "-fg", FG,
             "-title", "JuiceMind", "-e", "sh", "-c",
             "cat %s/banner; exec bash --norc -i" % FB_DIR)

    print("nested desktop up: fluxbox on %s, vncviewer on :1 (pid %d)"
          % (NEST_DISPLAY, viewer.pid))
    print("root menu -> New terminal / Python REPL / Window list / About")

    try:
        while True:
            time.sleep(1)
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
