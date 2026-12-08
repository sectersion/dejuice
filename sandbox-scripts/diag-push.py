"""Push text into the container's clipboard over RFB, and read it back.

An RFB client can push text into the container's clipboard.  TigerVNC's X
server takes the CLIPBOARD selection on a client's behalf when that client
announces a clipboard (vncHandleClipboardAnnounce), and then asks that same
client for the text when an X client wants the selection
(vncRequestClipboard -> SConnection::requestClipboard ->
handleClipboardData -> vncHandleClipboardData).  So one ClientCutText from a
client is enough to put text on :1's CLIPBOARD.

The platform's own browser client never sends one -- noVNC's paste handler is
never bound -- but the wire allows it, so this script does it by hand.

Both forms are tried:

  * the legacy one: a ClientCutText with a positive length;
  * the extended one: a notify and then a provide, which is what noVNC's
    extendedClipboardProvide builds.

Then :1's CLIPBOARD is read back with xsel, which is the proof.  The script
keeps watching the selection afterwards, so a push that arrives from outside
-- from the browser, over the platform's own RFB connection -- shows up in the
log too.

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

ENV = dict(os.environ)
ENV["LD_LIBRARY_PATH"] = LIBDIR + ":" + PREFIX + "/lib/x86_64-linux-gnu"
ENV["PATH"] = PREFIX + "/usr/bin:" + ENV["PATH"]

LEGACY_MARK = "PUSH-LEGACY-1"
EXTENDED_MARK = "PUSH-EXTENDED-1"

# rfb/clipboardTypes.h
CLIP_UTF8 = 1
CLIP_NOTIFY = 1 << 27
CLIP_PROVIDE = 1 << 28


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


def read_clip(display=":1"):
    """Read :1's CLIPBOARD back with xsel."""
    try:
        out = subprocess.run([XSEL, "-b", "-o"], env=dict(ENV, DISPLAY=display),
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             timeout=10)
    except subprocess.TimeoutExpired:
        return "<timeout>"
    return out.stdout.decode("utf8", "replace").strip()


def recv_exact(sock, n):
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise EOFError("the server closed the connection")
        buf += chunk
    return buf


def connect():
    """An RFB 3.8 handshake with security type None, and nothing else."""
    sock = socket.create_connection(("127.0.0.1", 5901), timeout=10)
    sock.settimeout(10)
    version = recv_exact(sock, 12)
    print("  server version: %r" % version)
    sock.sendall(b"RFB 003.008\n")
    count = recv_exact(sock, 1)[0]
    types = list(recv_exact(sock, count))
    print("  security types: %r" % types)
    if 1 not in types:
        raise RuntimeError("no 'None' security, offered %r" % types)
    sock.sendall(bytes([1]))
    if struct.unpack(">I", recv_exact(sock, 4))[0] != 0:
        raise RuntimeError("the security handshake failed")
    sock.sendall(bytes([1]))          # ClientInit: share everything
    header = recv_exact(sock, 24)     # ServerInit, without the name
    width, height = struct.unpack(">HH", header[0:4])
    print("  server init: %dx%d" % (width, height))
    return sock


def cut_text(payload, extended=False):
    """A ClientCutText message.  An extended one carries a negative length."""
    length = (-len(payload) if extended else len(payload)) & 0xFFFFFFFF
    return struct.pack(">BBBBI", 6, 0, 0, 0, length) + payload


def push_legacy(text):
    """The plain form: the text, and a length that says how much of it."""
    sock = connect()
    sock.sendall(cut_text(text.encode()))
    print("  sent: %s" % cut_text(text.encode()).hex())
    return sock


def push_extended(text):
    """The extended form: a notify, then a provide with the deflated text."""
    sock = connect()
    body = struct.pack(">I", len(text)) + text.encode()
    deflate = zlib.compressobj()
    payload = deflate.compress(body) + deflate.flush(zlib.Z_SYNC_FLUSH)
    notify = cut_text(struct.pack(">I", CLIP_NOTIFY | CLIP_UTF8), extended=True)
    provide = cut_text(struct.pack(">I", CLIP_PROVIDE | CLIP_UTF8) + payload,
                       extended=True)
    sock.sendall(notify)
    sock.sendall(provide)
    print("  sent notify: %s" % notify.hex())
    print("  sent provide: %s" % provide.hex())
    return sock


def selftest():
    """The message builders, checked against the bytes TigerVNC reads."""
    # a legacy ClientCutText: type 6, three pad bytes, the length, the text
    assert cut_text(b"AB") == bytes.fromhex("06000000000000024142"), \
        cut_text(b"AB").hex()
    # an extended one: the same header with a negative length, then the flags
    notify = cut_text(struct.pack(">I", CLIP_NOTIFY | CLIP_UTF8), extended=True)
    assert notify == bytes.fromhex("06000000fffffffc08000001"), notify.hex()
    # a provide: the flags word, then the deflated [u32 length][text]
    body = struct.pack(">I", 5) + b"hello"
    deflate = zlib.compressobj()
    payload = deflate.compress(body) + deflate.flush(zlib.Z_SYNC_FLUSH)
    provide = cut_text(struct.pack(">I", CLIP_PROVIDE | CLIP_UTF8) + payload,
                       extended=True)
    assert provide[:8] == bytes.fromhex("06000000") + \
        struct.pack(">i", -(4 + len(payload))), provide[:8].hex()
    out = zlib.decompressobj().decompress(payload)
    assert out == body, out
    print("  selftest ok")


def main():
    watch = int(sys.argv[1]) if len(sys.argv) > 1 else 30

    print("=== unpacking the tarball for xsel ===")
    print("  xsel:", unpack())
    selftest()

    print()
    print("=== the legacy push: %r ===" % LEGACY_MARK)
    legacy = push_legacy(LEGACY_MARK)
    time.sleep(1)
    after_legacy = read_clip()
    print("  :1's clipboard: %r" % after_legacy)

    print()
    print("=== the extended push: %r ===" % EXTENDED_MARK)
    extended = push_extended(EXTENDED_MARK)
    time.sleep(1)
    after_extended = read_clip()
    print("  :1's clipboard: %r" % after_extended)

    print()
    print("=== watching the selection, in case a push arrives from outside ===")
    last = after_extended
    for i in range(watch):
        time.sleep(1)
        got = read_clip()
        if got != last:
            print("  %2ds: %r" % (i + 1, got))
            last = got
    print("  %2ds: %r" % (watch, last))

    print()
    print("=== summary ===")
    print("  the legacy push landed: %s" % (after_legacy == LEGACY_MARK))
    print("  the extended push landed: %s" % (after_extended == EXTENDED_MARK))
    print("=== done ===")
    legacy.close()
    extended.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
