"""What does the platform's own VNC server do with cut text?

The browser's canvas is an RFB client of the container's :1 -- the X server the
platform starts (`tigervncserver -localhost no -SecurityTypes None
-geometry 1280x728 -xstartup /opt/xstartup -fg :1`, listening on 5901).  For
the container to hand text to the browser it has to own a selection on :1, and
the platform's X server has to turn that selection into a cut text message.

Two observers, because they answer different questions:

  * a raw RFB client of our own, which speaks only the legacy protocol.  If
    it sees the text, the server sent it as a plain ServerCutText -- the one
    the platform's JavaScript client understands.
  * TigerVNC's own vncviewer, attached to the platform's :1 with a local
    display of our own.  If it sees the text, the server sends cut text at
    all -- possibly only over the extended clipboard extension, which the
    legacy observer would miss.

And two selections, because TigerVNC's X server treats PRIMARY and CLIPBOARD
differently.

Everything prints to stdout, which the IDE's Console panel shows.
"""

import os
import socket
import struct
import subprocess
import sys
import time

PREFIX = "/opt/xfce"
LIBDIR = PREFIX + "/usr/lib/x86_64-linux-gnu"
TARBALL = "/root/JuiceMind/project/xfce-debs.tar.gz"
XSEL = PREFIX + "/usr/bin/xsel"

CLIP_MARK = "CLIP-TEST-1"
PRIM_MARK = "PRIM-TEST-1"

ENV = dict(os.environ)
ENV["LD_LIBRARY_PATH"] = LIBDIR + ":" + PREFIX + "/lib/x86_64-linux-gnu"
ENV["PATH"] = PREFIX + "/usr/bin:" + ENV["PATH"]


def unpack():
    """xsel lives in the shipped tarball, so unpack it before using it."""
    if os.path.exists(XSEL):
        return True
    if not os.path.exists(TARBALL):
        return False
    os.makedirs("/tmp/debs", exist_ok=True)
    subprocess.call(["tar", "xzf", TARBALL, "-C", "/tmp/debs"])
    for name in sorted(os.listdir("/tmp/debs")):
        if name.endswith(".deb"):
            subprocess.call(["dpkg-deb", "-x", "/tmp/debs/" + name, PREFIX])
    return os.path.exists(XSEL)


def spawn(*args):
    """A background process with its output discarded."""
    return subprocess.Popen(list(args), env=ENV,
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)


def read_xsel(display, target):
    """Read a selection back with xsel."""
    flag = "-b" if target == "clipboard" else "-p"
    out = subprocess.run([XSEL, flag, "-o"], env=dict(ENV, DISPLAY=display),
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    return out.stdout.decode("utf8", "replace").strip()


def own(display, target, text):
    """Take a selection on a display and keep owning it."""
    flag = "-b" if target == "clipboard" else "-p"
    proc = subprocess.Popen([XSEL, flag, "-i", "-n"],
                            env=dict(ENV, DISPLAY=display),
                            stdin=subprocess.PIPE,
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)
    proc.stdin.write(text.encode())
    proc.stdin.close()
    return proc


def sockets():
    """The container's TCP sockets, parsed out of /proc/net/tcp.

    Every RFB client of the platform's X server is one TCP connection to
    port 5901: ours directly, the browser's through the socat proxy that
    fronts the unix socket the platform hands out.  So the count of
    established connections to 5901 is the count of clients the X server
    has -- and that is what decides whether the browser is watching this
    X server at all.
    """
    rows = []
    for path in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            with open(path) as fh:
                fh.readline()
                for line in fh:
                    f = line.split()
                    lp = int(f[1].rsplit(":", 1)[1], 16)
                    rp = int(f[2].rsplit(":", 1)[1], 16)
                    rows.append((lp, rp, {"01": "ESTAB", "0A": "LISTEN"}.get(f[3], f[3])))
        except (IOError, OSError):
            pass
    return rows


def show_sockets(when):
    """Print the sockets that have something to do with the VNC server."""
    rows = sockets()
    clients = [r for r in rows if r[0] == 5901 and r[2] == "ESTAB"]
    print("  %s: %d established connection(s) to :5901 (the X server)" %
          (when, len(clients)))
    for lp, rp, st in sorted(rows):
        if 5901 in (lp, rp) or 6080 in (lp, rp):
            print("    %-5s local %d -> remote %d" % (st, lp, rp))


def windows(display):
    """The raw xwininfo output for a display, so we can see what is on it.

    The children are listed as `0x200002 "name": ...`, so the name is not at
    the start of the line -- print the whole thing rather than parse it.
    """
    out = subprocess.run(["xwininfo", "-root", "-children", "-display", display],
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    return out.stdout.decode("utf8", "replace").strip()


def desktop_processes():
    """The window manager / desktop processes running in the container."""
    out = subprocess.run(["ps", "-eo", "pid,args"], stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT)
    hits = []
    for line in out.stdout.decode("utf8", "replace").splitlines():
        if any(k in line for k in ("xfce", "xfwm", "xfdesktop", "xfpanel", "thunar",
                                   "xfce4-session", "xstartup", "matchbox")):
            hits.append(line.strip())
    return hits


def peers():
    """The processes that are talking to the X server on :5901.

    Each RFB client of the X server is one TCP connection to 5901, and each
    such connection is one process in this container: our own raw client, our
    own vncviewer, or -- if the browser is watching this X server -- a socat
    child holding the unix socket the platform hands out.  So the process
    list is the list of clients, and it says who is really there.
    """
    inodes = {}
    try:
        with open("/proc/net/tcp") as fh:
            fh.readline()
            for line in fh:
                f = line.split()
                rp = int(f[2].rsplit(":", 1)[1], 16)
                if rp == 5901 and f[3] == "01":
                    inodes[f[9]] = int(f[1].rsplit(":", 1)[1], 16)
    except (IOError, OSError):
        pass
    out = []
    for pid in sorted(os.listdir("/proc")):
        if not pid.isdigit():
            continue
        try:
            cmd = open("/proc/%s/cmdline" % pid, "rb").read().replace(b"\0", b" ").decode().strip()
            fds = os.listdir("/proc/%s/fd" % pid)
        except (IOError, OSError):
            continue
        for fd in fds:
            try:
                link = os.readlink("/proc/%s/fd/%s" % (pid, fd))
            except OSError:
                continue
            if link.startswith("socket:[") and link[8:-1] in inodes:
                out.append((inodes[link[8:-1]], int(pid), cmd[:60]))
                break
    return sorted(out)


class RFB(object):
    """A raw RFB client: handshake, then just read the bytes."""

    def __init__(self, port, timeout=5):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=timeout)
        self.port = port

    def _recv(self, n):
        buf = b""
        while len(buf) < n:
            chunk = self.sock.recv(n - len(buf))
            if not chunk:
                raise EOFError("server closed the connection")
            buf += chunk
        return buf

    def handshake(self):
        """RFB 3.8 handshake, security type None."""
        version = self._recv(12)
        print("    server version: %r" % version)
        self.sock.sendall(b"RFB 003.008\n")
        count = self._recv(1)[0]
        if count == 0:
            reason = self._recv(struct.unpack(">I", self._recv(4))[0])
            raise RuntimeError("server refused: %r" % reason)
        types = list(self._recv(count))
        if 1 not in types:
            raise RuntimeError("no 'None' security, offered %r" % types)
        self.sock.sendall(bytes([1]))
        if struct.unpack(">I", self._recv(4))[0] != 0:
            raise RuntimeError("security handshake failed")
        self.sock.sendall(bytes([1]))          # ClientInit, shared
        header = self._recv(24)                # ServerInit: size, format, name len
        width, height = struct.unpack(">HH", header[0:4])
        name_len = struct.unpack(">I", header[20:24])[0]
        name = self._recv(name_len)
        print("    server init: %dx%d, name %r" % (width, height, name))
        return types

    def read_raw(self, seconds):
        """Read the byte stream for a while.  No message parsing."""
        deadline = time.time() + seconds
        self.sock.settimeout(0.5)
        data = b""
        while time.time() < deadline:
            try:
                chunk = self.sock.recv(65536)
            except socket.timeout:
                continue
            except OSError:
                break
            if not chunk:
                break
            data += chunk
        return data


def main():
    print("=== unpacking the tarball for xsel ===")
    print("  xsel:", unpack())

    print()
    print("=== who is on the VNC server ===")
    before = peers()
    show_sockets("before our own client")
    ps = subprocess.run(["ps", "-eo", "pid,args"], stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT)
    for line in ps.stdout.decode("utf8", "replace").splitlines():
        if "socat" in line or "tigervnc" in line or "websockify" in line:
            print("   ", line.strip()[:170])

    # Our own X server, so the vncviewer has a local display to hold a
    # selection on.
    print()
    print("=== our own X server on :2, and a vncviewer of the platform's :1 ===")
    spawn("Xtigervnc", ":2", "-geometry", "800x600", "-SecurityTypes", "None",
          "-rfbport", "5902")
    for _ in range(50):
        if subprocess.call(["xdpyinfo", "-display", ":2"],
                           stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL) == 0:
            break
        time.sleep(0.2)
    viewer = spawn("vncviewer", "-display", ":2", "-geometry", "640x480",
                   "localhost:5901")
    time.sleep(4)
    print("  vncviewer pid %d" % viewer.pid)
    print("  vncviewer alive: %s" % (viewer.poll() is None))
    print("  windows on :2:")
    for line in windows(":2").splitlines():
        print("    " + line[:150])

    raw = RFB(5901)
    raw.handshake()
    print("  the raw client is connected too")
    raw2 = RFB(5901)
    raw2.handshake()
    print("  a second raw client is connected too")
    show_sockets("after our own clients connected")

    seen = {}
    for target, marker in (("clipboard", CLIP_MARK), ("primary", PRIM_MARK)):
        print()
        print("=== owning :1's %s with %r ===" % (target, marker))
        holder = own(":1", target, marker)
        data = raw.read_raw(6)
        data2 = raw2.read_raw(0.5)
        print("  the vncviewer saw: clipboard=%r primary=%r"
              % (read_xsel(":2", "clipboard"), read_xsel(":2", "primary")))
        print("  raw client 1 got %d bytes, marker present: %s"
              % (len(data), marker.encode() in data))
        print("  raw client 2 got %d bytes, marker present: %s"
              % (len(data2), marker.encode() in data2))
        seen[target] = (len(data), marker.encode() in data,
                        len(data2), marker.encode() in data2)
        holder.terminate()
        time.sleep(1)

    # The summary is last, because the IDE console only shows the last few
    # rows of output -- anything printed earlier scrolls out of sight.
    print()
    print("=== summary ===")
    print("  vncviewer alive: %s" % (viewer.poll() is None))
    print("  windows on :2:")
    for line in windows(":2").splitlines():
        print("    " + line[:150])
    print("  the clients of the X server on :5901:")
    for port, pid, cmd in peers():
        print("    from port %-6d pid %-7d %s" % (port, pid, cmd))
    print("  windows on the platform's :1:")
    for line in windows(":1").splitlines():
        print("    " + line[:150])
    print("  desktop processes running:")
    for line in desktop_processes():
        print("    " + line[:150])
    print("  the clients that were there before we started:")
    for port, pid, cmd in before:
        print("    from port %-6d pid %-7d %s" % (port, pid, cmd))
    print("  raw clients saw the marker: %r" % (
        {t: (v[1], v[3]) for t, v in seen.items()},))
    print("=== done ===")
    return 0


if __name__ == "__main__":
    sys.exit(main())
