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

    raw = RFB(5901)
    raw.handshake()
    print("  the raw client is connected too")

    for target, marker in (("clipboard", CLIP_MARK), ("primary", PRIM_MARK)):
        print()
        print("=== owning :1's %s with %r ===" % (target, marker))
        holder = own(":1", target, marker)
        data = raw.read_raw(6)
        print("  the vncviewer saw: clipboard=%r primary=%r"
              % (read_xsel(":2", "clipboard"), read_xsel(":2", "primary")))
        print("  the raw client got %d bytes, marker present: %s"
              % (len(data), marker.encode() in data))
        holder.terminate()
        time.sleep(1)

    print()
    print("=== done ===")
    return 0


if __name__ == "__main__":
    sys.exit(main())
