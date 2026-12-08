"""XFCE 4.16 running fullscreen inside the JuiceMind graphics container.

The image has no XFCE and no network to fetch it, so we ship it: 14 Ubuntu
debs (xfwm4, xfce4-panel, and the eight runtime libraries the image is
missing) as one tarball in the project, extracted to /opt/xfce and run with
LD_LIBRARY_PATH.  Nothing is installed -- dpkg-deb -x just unpacks.

Then the nested-X trick from nested.py shows it on the platform's canvas:

    Xtigervnc :2          our own X server, RFB on 5902
    xfwm4 --display :2    XFCE's window manager
    xfce4-panel           XFCE's panel (the Applications menu)
    vncviewer :1          the nested desktop, as one window on the platform canvas

Two things make this harder than fluxbox:

  * xfwm4 hardcodes PACKAGE_DATADIR/defaults = /usr/share/xfwm4/defaults and
    exits(1) when it is missing.  /usr is a read-only bind in the sandbox, so
    we patch those 15 bytes in the ELF to point at our own prefix.
  * xfconfd must own org.xfce.Xfconf on a session bus, or xfwm4's xfconf proxy
    is NULL and the WM aborts.  We run dbus-daemon ourselves and start
    xfconfd by its real path (the dbus service file's Exec is absolute).

Run it as the project's main.py in a graphics container.
"""
import os
import subprocess
import sys
import time

PREFIX = "/opt/xfce"
LIBDIR = PREFIX + "/usr/lib/x86_64-linux-gnu"
TARBALL = "/root/JuiceMind/project/xfce-debs.tar.gz"
DEFAULTS_SRC = PREFIX + "/usr/share/xfwm4/defaults"
DEFAULTS_DIR = "/opt/xfwm4"          # where the patched binary looks
NEST_DISPLAY = ":2"
NEST_PORT = 5902
GEOMETRY = "1280x728"

# The path xfwm4 has baked in, and the one we want.  15 bytes fits in place:
# "/opt/xfwm4\0" is 11 bytes and the leftover becomes a harmless stray string.
OLD_PATH = b"/usr/share/xfwm4"
NEW_PATH = b"/opt/xfwm4\x00"

ENV = dict(os.environ)
ENV["LD_LIBRARY_PATH"] = LIBDIR + ":" + PREFIX + "/lib/x86_64-linux-gnu"
ENV["XDG_DATA_DIRS"] = "/usr/share:" + PREFIX + "/usr/share"
ENV["XDG_CONFIG_DIRS"] = "/etc/xdg:" + PREFIX + "/etc/xdg"
ENV["XDG_RUNTIME_DIR"] = "/tmp/runtime-JuiceMind"
ENV["PATH"] = (PREFIX + "/usr/bin:" + LIBDIR + "/xfce4/xfconf:" + ENV["PATH"])


def spawn(*args, **kw):
    """Start a background process, detached, with its output discarded."""
    kw.setdefault("stdout", subprocess.DEVNULL)
    kw.setdefault("stderr", subprocess.DEVNULL)
    return subprocess.Popen(list(args), **kw)


def spawn_env(*args, **kw):
    """Same, but with our own environment (LD_LIBRARY_PATH and friends).

    The env is a default, not an argument: passing env= here too would hand
    Popen the keyword twice and raise TypeError.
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


def patch_defaults_path(binary=None, src=None, defaults_dir=None):
    """Point xfwm4's baked-in PACKAGE_DATADIR at our writable prefix.

    Every copy of the string is replaced: a second occurrence (say in
    .dynstr) would leave the WM looking in the read-only /usr.
    Returns the number of occurrences patched.
    """
    binary = binary or PREFIX + "/usr/bin/xfwm4"
    src = src or DEFAULTS_SRC
    defaults_dir = defaults_dir or DEFAULTS_DIR
    with open(binary, "rb") as fh:
        blob = bytearray(fh.read())
    at = blob.find(OLD_PATH)
    if at < 0:
        return 0                         # already patched, or an unexpected build
    patched = 0
    while at >= 0:
        blob[at:at + len(NEW_PATH)] = NEW_PATH
        patched += 1
        at = blob.find(OLD_PATH, at + len(NEW_PATH))
    with open(binary, "wb") as fh:
        fh.write(bytes(blob))
    os.makedirs(defaults_dir, exist_ok=True)
    with open(src, "rb") as fin, open(defaults_dir + "/defaults", "wb") as fout:
        fout.write(fin.read())
    return patched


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


def main():
    if not unpack_debs():
        print("no deb tarball at %s -- upload xfce-debs.tar.gz first" % TARBALL)
        return 1
    patch_defaults_path()

    start_dbus()
    spawn_env(LIBDIR + "/xfce4/xfconf/xfconfd")

    server = spawn_env("Xtigervnc", NEST_DISPLAY, "-geometry", GEOMETRY,
                       "-SecurityTypes", "None", "-rfbport", str(NEST_PORT))
    if not wait_for(lambda: display_ready(NEST_DISPLAY)):
        print("nested X server on %s never came up" % NEST_DISPLAY)
        server.terminate()
        return 1

    wm = spawn_env(PREFIX + "/usr/bin/xfwm4", "--display", NEST_DISPLAY)
    if not wait_for(lambda: wm.poll() is None, timeout=5.0):
        print("xfwm4 died -- check that xfconfd owns org.xfce.Xfconf")
        return 1

    panel_env = dict(ENV, DISPLAY=NEST_DISPLAY)
    spawn_env(PREFIX + "/usr/bin/xfce4-panel", env=panel_env)

    # The nested desktop as one window on the platform's display.  The kiosk
    # fluxbox on :1 force-maximizes it, so it fills the canvas exactly.
    viewer = spawn_env("vncviewer", "-display", os.environ.get("DISPLAY", ":1"),
                       "-geometry", GEOMETRY, "localhost:%d" % NEST_PORT)

    print("XFCE up: xfwm4 + xfce4-panel on %s, vncviewer on :1 (pid %d)"
          % (NEST_DISPLAY, viewer.pid))
    print("the panel's Applications menu launches programs inside the desktop")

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
