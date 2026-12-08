"""The extended clipboard, spoken the way the platform's browser client speaks it.

The browser's canvas is an RFB client of the container's :1 -- the X server the
platform starts.  TigerVNC's X server does not send the legacy ServerCutText
to a client that has negotiated the extended clipboard.  It sends a *notify*,
waits for the client's *request*, and answers with a zlib deflated *provide*.

So this script runs the browser's side of that exchange by hand:

  * SetEncodings with TigerVNC's extended-clipboard pseudo-encoding,
  * the same caps message the platform's JavaScript client sends,
  * a request once the server notifies us of a change,
  * and then it prints the deflated payload it gets back, and the text.

A second client stays on the legacy protocol, so both forms show up in one
run.

Everything prints to stdout, which the IDE's Console panel shows.
"""

import os
import socket
import struct
import subprocess
import sys
import time
import zlib

PREFIX = "/opt/xfce"
LIBDIR = PREFIX + "/usr/lib/x86_64-linux-gnu"
TARBALL = "/root/JuiceMind/project/xfce-debs.tar.gz"
XSEL = PREFIX + "/usr/bin/xsel"

MARK = "CLIP-EXT-1"

# rfb/clipboardTypes.h
CLIP_UTF8 = 1
CLIP_CAPS = 1 << 24
CLIP_REQUEST = 1 << 25
CLIP_PEEK = 1 << 26
CLIP_NOTIFY = 1 << 27
CLIP_PROVIDE = 1 << 28

# The browser's client offers all five actions, and one format (UTF8).
BROWSER_ACTIONS = CLIP_CAPS | CLIP_REQUEST | CLIP_PEEK | CLIP_NOTIFY | CLIP_PROVIDE

ACTION_NAMES = {CLIP_CAPS: "caps", CLIP_REQUEST: "request", CLIP_PEEK: "peek",
                CLIP_NOTIFY: "notify", CLIP_PROVIDE: "provide"}

# TigerVNC's "extended clipboard" pseudo-encoding.  Without it the server
# never negotiates the extension at all.
PSEUDO_EXT_CLIPBOARD = 0xC0A1E5CE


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


def own(display, target, text):
    """Take a selection on a display and keep owning it."""
    flag = "-b" if target == "clipboard" else "-p"
    env = dict(os.environ)
    env["LD_LIBRARY_PATH"] = LIBDIR + ":" + PREFIX + "/lib/x86_64-linux-gnu"
    env["PATH"] = PREFIX + "/usr/bin:" + env["PATH"]
    proc = subprocess.Popen([XSEL, flag, "-i", "-n"],
                            env=env, stdin=subprocess.PIPE,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    proc.stdin.write(text.encode())
    proc.stdin.close()
    return proc


def flags_word(actions, formats):
    """The 4 byte flags word: actions in the top byte, formats in the low one.

    The browser's own builder puts the formats in the last byte only, so this
    masks them to 8 bits to stay byte for byte identical.
    """
    return struct.pack(">I", (actions & 0xFF000000) | (formats & 0xFF))


def client_cut_text(payload, extended=True):
    """A ClientCutText message.  An extended message carries a negative length."""
    length = (-len(payload) if extended else len(payload)) & 0xFFFFFFFF
    return struct.pack(">BBBBI", 6, 0, 0, 0, length) + payload


def browser_caps():
    """Exactly the caps message the platform's JavaScript client sends.

    The flags word says "I can caps, request, peek, notify and provide", the
    format byte says UTF8, and the one size that follows is zero -- which
    TigerVNC reads as "notify me, but do not push the text at me".
    """
    return client_cut_text(flags_word(BROWSER_ACTIONS, CLIP_UTF8) + struct.pack(">I", 0))


def browser_request():
    """The request the client sends when the server notifies it of a change."""
    return client_cut_text(flags_word(CLIP_REQUEST, CLIP_UTF8))


def inflate(data):
    """The deflated body of a provide message.

    TigerVNC flushes the deflate stream as it goes, so the stream is not
    always finished: zlib.decompress() calls that an error, but a decompress
    object hands back what it has.
    """
    for wbits in (15, -15):
        try:
            out = zlib.decompressobj(wbits).decompress(data)
        except zlib.error:
            continue
        if out:
            return out
    raise ValueError("could not inflate %r" % (data[:40],))


def decode_cut_text(length, payload):
    """(kind, flags, body) for a ServerCutText message.

    A positive length is the legacy protocol: the payload is the text.  A
    negative length is the extended one: the payload starts with the same
    flags word, and what follows depends on the action.  The action bits are
    a set, not a single value -- the server's own caps message carries all
    five at once.
    """
    if length >= 0:
        return ("legacy", 0, payload)
    flags = struct.unpack(">I", payload[:4])[0]
    action = flags & 0xFF000000
    formats = flags & 0xFFFF
    rest = payload[4:]
    if action & CLIP_CAPS:
        sizes = []
        for bit in range(16):
            if formats & (1 << bit):
                sizes.append(struct.unpack(">I", rest[:4])[0])
                rest = rest[4:]
        return ("caps", flags, sizes)
    if action & CLIP_PROVIDE:
        raw = inflate(rest)
        length = struct.unpack(">I", raw[:4])[0]
        return ("provide", flags, raw[4:4 + length])
    return (ACTION_NAMES.get(action, "action-0x%08x" % action), flags, rest)


class RFB(object):
    """A raw RFB client, with just enough parsing to follow the clipboard."""

    def __init__(self, port, timeout=10):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=timeout)

    def _recv(self, n, deadline):
        buf = b""
        while len(buf) < n:
            left = deadline - time.time()
            if left <= 0:
                return None
            self.sock.settimeout(left)
            try:
                chunk = self.sock.recv(n - len(buf))
            except socket.timeout:
                return None
            if not chunk:
                raise EOFError("server closed the connection")
            buf += chunk
        return buf

    def handshake(self):
        """RFB 3.8 handshake, security type None."""
        version = self._recv(12, time.time() + 5)
        if version is None:
            raise RuntimeError("no version from the server")
        print("    server version: %r" % version)
        self.sock.sendall(b"RFB 003.008\n")
        count = self._recv(1, time.time() + 5)[0]
        if count == 0:
            reason = self._recv(struct.unpack(">I", self._recv(4, time.time() + 5))[0],
                                time.time() + 5)
            raise RuntimeError("server refused: %r" % reason)
        types = list(self._recv(count, time.time() + 5))
        if 1 not in types:
            raise RuntimeError("no 'None' security, offered %r" % types)
        self.sock.sendall(bytes([1]))
        if struct.unpack(">I", self._recv(4, time.time() + 5))[0] != 0:
            raise RuntimeError("security handshake failed")
        self.sock.sendall(bytes([1]))          # ClientInit, shared
        header = self._recv(24, time.time() + 5)
        width, height = struct.unpack(">HH", header[0:4])
        name_len = struct.unpack(">I", header[20:24])[0]
        name = self._recv(name_len, time.time() + 5)
        print("    server init: %dx%d, name %r" % (width, height, name))

    def send_set_encodings(self, encodings):
        """Tell the server which encodings we take -- the pseudo one included."""
        msg = struct.pack(">BBH", 2, 0, len(encodings))
        # The pseudo encodings are negative int32s, but the bytes are the same
        # either way, so pack them unsigned.
        msg += b"".join(struct.pack(">I", e & 0xFFFFFFFF) for e in encodings)
        self.sock.sendall(msg)

    def read_message(self, deadline):
        """One server message: ("cut", length, payload) for a ServerCutText."""
        head = self._recv(1, deadline)
        if head is None:
            return None
        if head[0] == 3:
            rest = self._recv(7, deadline)
            if rest is None:
                return None
            length = struct.unpack(">i", rest[3:7])[0]
            payload = self._recv(abs(length), deadline)
            if payload is None:
                return None
            return ("cut", length, payload)
        if head[0] == 0:
            return ("framebuffer-update", None, None)
        if head[0] == 2:
            return ("bell", None, None)
        return ("message-%d" % head[0], None, None)

    def read_raw(self, seconds):
        """The byte stream for a while.  No message parsing."""
        deadline = time.time() + seconds
        data = b""
        while time.time() < deadline:
            self.sock.settimeout(max(0.05, deadline - time.time()))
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


def selftest():
    """The message builders and the decoder, checked against the browser's bytes."""
    assert browser_caps() == bytes.fromhex("06000000fffffff81f00000100000000"), \
        browser_caps().hex()
    body = struct.pack(">I", 5) + b"hello"
    payload = flags_word(CLIP_PROVIDE, CLIP_UTF8) + zlib.compress(body)
    kind, flags, got = decode_cut_text(-len(payload), payload)
    assert kind == "provide", kind
    assert got == b"hello", got
    # and the same, with the deflate stream flushed instead of finished
    d = zlib.compressobj()
    flushed = d.compress(body) + d.flush(zlib.Z_SYNC_FLUSH)
    payload = flags_word(CLIP_PROVIDE, CLIP_UTF8) + flushed
    kind, flags, got = decode_cut_text(-len(payload), payload)
    assert kind == "provide", kind
    assert got == b"hello", got
    print("  selftest ok")


def main():
    print("=== unpacking the tarball for xsel ===")
    print("  xsel:", unpack())
    selftest()

    print()
    print("=== the browser's client, speaking the extended clipboard ===")
    ext = RFB(5901)
    ext.handshake()
    ext.send_set_encodings([0, PSEUDO_EXT_CLIPBOARD])
    print("  sent SetEncodings with the extended-clipboard pseudo-encoding")
    ext.sock.sendall(browser_caps())
    print("  sent the browser's caps message: %s" % browser_caps().hex())

    print()
    print("=== a second client, left on the legacy protocol ===")
    legacy = RFB(5901)
    legacy.handshake()
    print("  it never sends SetEncodings, so the server keeps it on legacy")

    print()
    print("=== owning :1's clipboard with %r ===" % MARK)
    holder = own(":1", "clipboard", MARK)

    print()
    print("=== what the legacy client gets ===")
    raw = legacy.read_raw(6)
    print("  %d bytes: %r" % (len(raw), raw[:80]))
    print("  the marker is in there: %s" % (MARK.encode() in raw))

    print()
    print("=== what the browser's client gets ===")
    got = None
    deadline = time.time() + 8
    while time.time() < deadline and got is None:
        msg = ext.read_message(deadline)
        if msg is None:
            break
        if msg[0] != "cut":
            print("  (a %s message)" % msg[0])
            continue
        length, payload = msg[1], msg[2]
        if length >= 0:
            print("  legacy ServerCutText: %r" % payload)
            continue
        try:
            kind, flags, body = decode_cut_text(length, payload)
        except Exception as exc:
            print("  could not decode an extended message: %s" % exc)
            print("    payload head: %s" % payload[:32].hex())
            continue
        print("  extended %s, flags 0x%08x" % (kind, flags))
        if kind == "caps":
            print("    the server's sizes: %r" % (body,))
        elif kind == "notify":
            ext.sock.sendall(browser_request())
            print("    -> sent the browser's request")
        elif kind == "provide":
            got = body
            print("    payload head: %s" % payload[:24].hex())
            print("    deflated payload: %d bytes" % (len(payload) - 4))
            print("    text: %r" % body.decode("utf8", "replace"))

    holder.terminate()
    print()
    print("=== summary ===")
    print("  the legacy client saw the marker: %s" % (MARK.encode() in raw))
    print("  the browser-shaped client got: %r" % (got,))
    print("  the browser-shaped client got the marker: %s" %
          (got is not None and MARK.encode() in got))
    print("=== done ===")
    return 0


if __name__ == "__main__":
    sys.exit(main())
