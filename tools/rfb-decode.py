#!/usr/bin/env python3
"""Decode a captured RFB stream.

The platform's browser is the RFB client: its websocket frames carry base64
RFB bytes ({"type":"VNC_DATA","data":"..."}), so a tap of the page gives us
both directions of the stream.  This decodes them.

    rfb-decode.py dump.json          # the tap's window.__rfb.dump() output
    rfb-decode.py --selftest

Every multi-byte integer in the RFB protocol is big-endian (network order),
including the length word of an extended-clipboard message.  That length word
is *negative* for an extended message and its absolute value is the number of
bytes that follow it: the flags word, plus a deflated clipboard for a
"provide".  The flags word holds the action in its top byte (1 caps,
2 request, 4 peek, 8 notify, 0x10 provide) and the wanted formats in its low
16 bits (1 UTF-8, 2 RTF, 4 HTML, 8 DIB, 0x10 files).

ponytail: the server's stream is scanned for extended-clipboard messages
rather than parsed framebuffer updates -- the updates are the bulk of it and
carry nothing we want.
"""

import base64
import json
import sys
import zlib

ACTIONS = {0x01: "caps", 0x02: "request", 0x04: "peek",
           0x08: "notify", 0x10: "provide"}
FORMATS = {0x0001: "utf8", 0x0002: "rtf", 0x0004: "html",
           0x0008: "dib", 0x0010: "files"}
# TigerVNC's common/rfb/fenceTypes.h
FENCE_FLAGS = {0x01: "blockBefore", 0x02: "blockAfter", 0x04: "syncNext",
               0x80000000: "request"}

# The platform's browser client is noVNC, so the encodings it negotiates are
# noVNC's list.  TigerVNC's common/rfb/encodings.h has the pseudo-encodings.
ENCODINGS = {
    0: "Raw", 1: "CopyRect", 2: "RRE", 5: "Hextile", 7: "Tight",
    16: "ZRLE", 21: "JPEG", -260: "TightPNG",
    -223: "DesktopSize", -224: "LastRect", -239: "Cursor",
    -258: "QEMUKeyEvent", -307: "DesktopName", -308: "ExtendedDesktopSize",
    -309: "Xvp", -312: "Fence", -313: "ContinuousUpdates",
    -1063131698: "ExtendedClipboard", 1464686180: "VMwareCursor",
}


def encoding_names(nums):
    names = []
    for n in nums:
        if -32 <= n <= -23:
            names.append("quality %d" % (n + 32))
        elif -256 <= n <= -247:
            names.append("compress %d" % (n + 256))
        else:
            names.append(ENCODINGS.get(n, "?%d" % n))
    return names


def action_names(action):
    """The action byte is a bitmask and upstream tests the bits in order, so
    a "caps" announcement carries every bit set (0x1f)."""
    names = [name for bit, name in ACTIONS.items() if action & bit]
    return "+".join(names) or "action 0x%02x" % action


def fence_names(flags):
    """The fence flags word; the request bit is 1<<31."""
    names = [name for bit, name in FENCE_FLAGS.items() if flags & bit]
    return "+".join(names) or "none"

# The platform's browser client is noVNC, so its messages are standard RFB:
# 150 is EnableContinuousUpdates and 248 is ClientFence.


def u16(b, o):
    return (b[o] << 8) | b[o + 1]


def u32(b, o):
    return ((b[o] << 24) | (b[o + 1] << 16) | (b[o + 2] << 8) | b[o + 3])


def s32(b, o):
    v = u32(b, o)
    return v - 0x100000000 if v & 0x80000000 else v


def parse_client(b):
    """The client->server messages, in order."""
    out = []
    if not b.startswith(b"RFB "):
        return out
    out.append(("version", b[:12].decode("ascii", "replace")))
    i = 12
    if i < len(b):
        out.append(("security", "type %d" % b[i]))
        i += 1
    if i < len(b):
        out.append(("shared", "yes" if b[i] else "no"))
        i += 1
    while i < len(b):
        t = b[i]
        if t == 0:                                     # SetPixelFormat
            out.append(("SetPixelFormat",
                        "bpp %d depth %d big-endian %d true-colour %d "
                        "max %d/%d/%d shifts %d/%d/%d"
                        % (b[i + 4], b[i + 5], b[i + 6], b[i + 7],
                           u16(b, i + 8), u16(b, i + 10), u16(b, i + 12),
                           b[i + 14], b[i + 15], b[i + 16])))
            i += 20
        elif t == 1:                                   # FixColourMapEntries
            first, n = u16(b, i + 4), u16(b, i + 6)
            out.append(("FixColourMapEntries",
                        "first %d, %d entries" % (first, n)))
            i += 8 + 6 * n
        elif t == 2:                                   # SetEncodings
            n = u16(b, i + 2)
            enc = [s32(b, i + 4 + 4 * k) for k in range(n)]
            out.append(("SetEncodings", "%d: %s" % (n, encoding_names(enc))))
            i += 4 + 4 * n
        elif t == 3:                                   # FramebufferUpdateRequest
            out.append(("FramebufferUpdateRequest",
                        "incremental %d, %dx%d at %d,%d"
                        % (b[i + 1], u16(b, i + 6), u16(b, i + 8),
                           u16(b, i + 2), u16(b, i + 4))))
            i += 10
        elif t == 4:                                   # KeyEvent
            out.append(("KeyEvent", "down %d, keysym 0x%x" % (b[i + 1], u32(b, i + 4))))
            i += 8
        elif t == 5:                                   # PointerEvent
            out.append(("PointerEvent",
                        "mask %d, %d,%d" % (u16(b, i + 1), u16(b, i + 3), u16(b, i + 5))))
            i += 6
        elif t == 6:                                   # ClientCutText
            ln = s32(b, i + 4)
            if ln < 0:
                size = -ln
                flags = u32(b, i + 8)
                out.append(("ClientCutText",
                            "extended %s, formats %s, %d bytes"
                            % (action_names((flags >> 24) & 0xff),
                               format_names(flags & 0xffff), size)))
                i += 8 + size
            else:
                out.append(("ClientCutText", "%d bytes" % ln))
                i += 8 + ln
        elif t == 251:                                 # SetDesktopSize
            # TigerVNC reads the byte at offset 6 as the *screen count* and
            # the one at offset 7 as padding -- the reverse of the spec, and
            # exactly what noVNC's 24-byte message lines up with.
            screens = b[i + 6]
            out.append(("SetDesktopSize",
                        "%dx%d, flags %d, %d screens"
                        % (u16(b, i + 2), u16(b, i + 4), b[i + 7], screens)))
            if screens:
                out.append(("  screen", "%dx%d at %d,%d"
                            % (u16(b, i + 16), u16(b, i + 18),
                               u16(b, i + 12), u16(b, i + 14))))
            i += 8 + 16 * screens
        elif t == 150:                                 # EnableContinuousUpdates
            out.append(("EnableContinuousUpdates",
                        "%s, %dx%d at %d,%d"
                        % ("on" if b[i + 1] else "off", u16(b, i + 6), u16(b, i + 8),
                           u16(b, i + 2), u16(b, i + 4))))
            i += 10
        elif t == 248:                                 # ClientFence
            flags = u32(b, i + 4)
            n = b[i + 8]
            out.append(("ClientFence",
                        "flags %s, payload %r"
                        % (fence_names(flags), b[i + 9:i + 9 + n])))
            i += 9 + n
        else:
            out.append(("unknown type 0x%02x" % t, b[i + 1:i + 11].hex(" ")))
            break
    return out


def format_names(bits):
    names = [name for bit, name in FORMATS.items() if bits & bit]
    return "+".join(names) or "none"


def scan_extended(b, direction="server"):
    """The extended-clipboard messages in a stream.

    They ride in a ServerCutText (type 3, server->client) or a ClientCutText
    (type 6, client->server) whose length word is negative.
    """
    kind = 3 if direction == "server" else 6
    hits = []
    i = 0
    while True:
        i = b.find(bytes([kind, 0, 0, 0]), i)
        if i < 0:
            break
        if i + 8 > len(b):
            break
        ln = s32(b, i + 4)
        if ln >= 0:
            i += 1
            continue
        size = -ln
        if size < 4 or size > (1 << 20) or i + 8 + size > len(b):
            i += 1
            continue
        flags = u32(b, i + 8)
        action = (flags >> 24) & 0xff
        if action == 0:
            # not a clipboard message: a "03 00 00 00" that happens to sit in
            # the framebuffer's pixels with a negative-looking length after it
            i += 1
            continue
        hit = {
            "offset": i,
            "action": action_names(action),
            "formats": format_names(flags & 0xffff),
            "size": size,
        }
        # upstream reads the caps branch first, so a caps message (whose
        # action byte has every bit set) is not a provide
        if action & 0x10 and not action & 0x01:
            hit["clipboard"] = inflate_clipboard(b[i + 12:i + 8 + size])
        hits.append(hit)
        i += 8 + size
    return hits


def inflate_clipboard(payload):
    """The deflated clipboard of a "provide": u32 length + text per format."""
    try:
        raw = zlib.decompressobj().decompress(payload)
    except zlib.error as e:
        return "zlib error: %s" % e
    out = []
    o = 0
    while o + 4 <= len(raw):
        n = u32(raw, o)
        o += 4
        if o + n > len(raw):
            break
        out.append(raw[o:o + n].decode("utf-8", "replace"))
        o += n
    return out or raw[:64].decode("utf-8", "replace")


def selftest():
    """A hand-built stream: the bytes the platform's client actually sent."""
    stream = (b"RFB 003.008\n" + bytes([1, 1]) +
              bytes([0, 0, 0, 0]) + bytes([32, 24, 0, 1, 0, 255, 0, 255, 0, 255,
                                          0, 8, 16, 0, 0, 0]) +
              bytes([2, 0]) + (21).to_bytes(2, "big") + b"\x00" * 84 +
              bytes([3, 0]) + (0).to_bytes(2, "big") + (0).to_bytes(2, "big") +
              (1280).to_bytes(2, "big") + (728).to_bytes(2, "big") +
              # SetDesktopSize as noVNC writes it: 24 bytes, always one
              # screen entry even though it says "number of screens: 0"
              bytes([251, 0]) + (795).to_bytes(2, "big") + (561).to_bytes(2, "big") +
              bytes([1, 0]) + b"\x00" * 4 + b"\x00" * 4 +
              (795).to_bytes(2, "big") + (561).to_bytes(2, "big") + b"\x00" * 4 +
              # EnableContinuousUpdates(on, 0, 0, 795x561)
              bytes([150, 1]) + b"\x00" * 4 + (795).to_bytes(2, "big") +
              (561).to_bytes(2, "big") +
              # ClientFence: length 0
              bytes([248, 0, 0, 0]) + b"\x00" * 4 + bytes([0]) +
              bytes([6, 0, 0, 0]) + ((-4) & 0xffffffff).to_bytes(4, "big") +
              (0x02000001).to_bytes(4, "big"))
    msgs = parse_client(stream)
    kinds = [m[0] for m in msgs]
    assert "version" in kinds and "security" in kinds, kinds
    assert "SetPixelFormat" in kinds and "SetEncodings" in kinds, kinds
    assert "FramebufferUpdateRequest" in kinds, kinds
    assert "SetDesktopSize" in kinds, kinds
    assert "EnableContinuousUpdates" in kinds, kinds
    assert "ClientFence" in kinds, kinds
    fence = [m for m in msgs if m[0] == "ClientFence"][0]
    assert "flags none" in fence[1], fence
    assert "ClientCutText" in kinds, kinds
    cut = [m for m in msgs if m[0] == "ClientCutText"][0]
    assert "request" in cut[1] and "utf8" in cut[1], cut
    size = [m for m in msgs if m[0] == "SetDesktopSize"][0]
    assert "795x561" in size[1], size
    screen = [m for m in msgs if m[0] == "  screen"][0]
    assert "795x561 at 0,0" in screen[1], screen

    # A provide: flags 0x10000001, one deflated UTF-8 chunk.
    text = b"hello clipboard"
    z = zlib.compressobj()
    # the deflated stream holds a u32 length and then the bytes
    body = z.compress(len(text).to_bytes(4, "big") + text) + z.flush(zlib.Z_SYNC_FLUSH)
    provide = (bytes([3, 0, 0, 0]) + ((-(4 + len(body))) & 0xffffffff).to_bytes(4, "big") +
               (0x10000001).to_bytes(4, "big") + body)
    hits = scan_extended(provide, "server")
    assert len(hits) == 1, hits
    assert hits[0]["action"] == "provide", hits
    assert hits[0]["clipboard"] == ["hello clipboard"], hits
    print("ok: rfb-decode.py passes its checks")


def main():
    if "--selftest" in sys.argv:
        return selftest()
    path = sys.argv[1]
    with open(path) as f:
        dump = json.load(f)
    out = base64.b64decode(dump["out"]) if dump.get("out") else b""
    inn = base64.b64decode(dump["in"]) if dump.get("in") else b""
    print("== client -> server (%d bytes)" % len(out))
    for kind, detail in parse_client(out):
        print("  %-26s %s" % (kind, detail))
    for h in scan_extended(out, "client"):
        print("  %-26s extended %s, formats %s, %d bytes"
              % ("ClientCutText", h["action"], h["formats"], h["size"]))
    print("== server -> client (%d bytes)" % len(inn))
    hits = scan_extended(inn, "server")
    if not hits:
        print("  no extended clipboard messages")
    for h in hits:
        print("  %-8s formats %s, %d bytes%s"
              % (h["action"], h["formats"], h["size"],
                 "" if "clipboard" not in h
                 else "\n      clipboard: %r" % (h["clipboard"],)))
    for h in dump.get("ext", []):
        print("  [tap] offset %s %s formats 0x%04x"
              % (h.get("off"), h.get("name"), h.get("formats", 0)))


if __name__ == "__main__":
    main()
