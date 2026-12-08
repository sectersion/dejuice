// Tap the platform's RFB stream.  Install it as the page's initScript:
//
//   navigate_page(type:"reload", initScript: <the contents of this file>)
//
// The platform's page talks RFB over a websocket whose frames are JSON
// ({"type":"VNC_DATA","data":"<base64 RFB bytes>"}), so the tap decodes the
// base64 and keeps the raw bytes of both directions.
//
// window.__rfb.out  -- the client's bytes, as {t: ms, b: [..]} chunks
// window.__rfb.in   -- the server's bytes, same shape
// window.__rfb.ext  -- the extended-clipboard messages found in the server's
//                      stream, decoded (the framebuffer updates are noise, so
//                      only these are kept)
// window.__rfb.term -- the container's stdout, when it rides the same socket
// window.__rfb.dump() -> {"out": "<base64>", "in": "<base64>", "ext": [...]}
// window.__rfb.send(bytes) -> inject raw RFB bytes into the client's stream
// window.__rfb.selftest() -> check the message builders
//
// ponytail: the server's stream is kept whole (a few MB for a static desktop);
// swap it for a ring buffer if a session ever runs long enough to matter.

(() => {
  const tap = (window.__rfb = {out: [], in: [], ext: [], term: [], scanFrom: 0});

  const unb64 = (s) => {
    const raw = atob(s);
    const u = new Uint8Array(raw.length);
    for (let i = 0; i < raw.length; i++) u[i] = raw.charCodeAt(i);
    return u;
  };

  const toB64 = (bytes) => {
    let s = '';
    for (let i = 0; i < bytes.length; i += 0x8000) {
      s += String.fromCharCode.apply(null, bytes.slice(i, i + 0x8000));
    }
    return btoa(s);
  };

  const concat = (parts) => {
    let n = 0;
    for (const p of parts) n += p.length;
    const u = new Uint8Array(n);
    let o = 0;
    for (const p of parts) {
      u.set(p, o);
      o += p.length;
    }
    return u;
  };

  // the chunks are {t, b} records, so the bytes have to come out of them first
  const flat = (dir) => concat(tap[dir].map((c) => Uint8Array.from(c.b)));

  // The extended clipboard: a ServerCutText (type 3) whose length word is
  // negative.  The length is big-endian, so the first byte is 0xff and the
  // payload is |len| bytes: the flags word (4) and, for a provide, the
  // deflated clipboard.
  const EXT = [0x03, 0x00, 0x00, 0x00, 0xff];

  const ACTIONS = {
    0x01: 'caps', 0x02: 'request', 0x04: 'peek',
    0x08: 'notify', 0x10: 'provide',
  };

  // the action byte is a bitmask: a "caps" announcement carries every bit
  const actionNames = (action) => {
    const names = Object.keys(ACTIONS)
      .map((k) => (action & Number(k) ? ACTIONS[k] : null))
      .filter(Boolean);
    return names.join('+') || ('action 0x' + action.toString(16));
  };

  const scan = () => {
    const buf = flat('in');
    let i = tap.scanFrom;
    while (i + 8 <= buf.length) {
      let hit = -1;
      for (let j = i; j + 5 <= buf.length; j++) {
        let ok = true;
        for (let k = 0; k < 5; k++) if (buf[j + k] !== EXT[k]) { ok = false; break; }
        if (ok) { hit = j; break; }
      }
      if (hit < 0) { tap.scanFrom = Math.max(i, buf.length - 4); return; }
      const len = ((buf[hit + 4] << 24) | (buf[hit + 5] << 16) |
                   (buf[hit + 6] << 8) | buf[hit + 7]) | 0;
      const size = -len;
      if (size < 4) { i = hit + 1; continue; }
      if (hit + 8 + size > buf.length) return;   // wait for the rest
      const body = buf.slice(hit + 8, hit + 8 + size);
      const flags = ((body[0] << 24) | (body[1] << 16) | (body[2] << 8) | body[3]) >>> 0;
      const action = (flags >>> 24) & 0xff;
      // a "03 00 00 00" sitting in the framebuffer's pixels with a
      // negative-looking length after it is not a clipboard message
      if (action === 0 || size > (1 << 20)) { i = hit + 1; continue; }
      tap.ext.push({
        t: Date.now(),
        off: hit,
        action: action,
        name: actionNames(action),
        formats: flags & 0xffff,
        size: size,
        payload: toB64(body),
      });
      i = hit + 8 + size;
    }
    tap.scanFrom = i;
  };

  const feed = (dir, bytes) => {
    tap[dir].push({t: Date.now(), b: Array.from(bytes)});
    if (dir === 'in') scan();
  };

  // the socket that carried the RFB frames: the one to push client -> server
  // bytes onto, so the X server sees them as if the platform's own client
  // had sent them
  let vncSocket = null;

  const WebSocket = window.WebSocket;
  window.WebSocket = function (url, protocols) {
    const ws = new WebSocket(url, protocols);
    const send = ws.send.bind(ws);
    ws.send = (data) => {
      if (typeof data === 'string') {
        try {
          const j = JSON.parse(data);
          if (j.type === 'VNC_DATA' && j.data) {
            vncSocket = ws;
            feed('out', unb64(j.data));
          }
        } catch (e) { /* not ours */ }
      }
      return send(data);
    };
    ws.addEventListener('message', (e) => {
      if (typeof e.data === 'string') {
        try {
          const j = JSON.parse(e.data);
          if (j.type === 'VNC_DATA' && j.data) {
            vncSocket = ws;
            feed('in', unb64(j.data));
          }
          // the runner's stdout, on the same socket as the RFB stream
          if (j.type === 'TERMINAL_MESSAGE' && j.message) tap.term.push(j.message);
        } catch (err) { /* not ours */ }
      }
    });
    return ws;
  };
  window.WebSocket.prototype = WebSocket.prototype;
  Object.assign(window.WebSocket, WebSocket);

  tap.dump = () => ({
    out: toB64(flat('out')),
    in: toB64(flat('in')),
    ext: tap.ext,
    term: tap.term.join(''),
  });

  // --- builders for the messages we push into the client -> server stream ---

  const be32 = (n) => [(n >>> 24) & 0xff, (n >>> 16) & 0xff, (n >>> 8) & 0xff, n & 0xff];

  // legacy ClientCutText (type 6): three pad bytes, a big-endian length, the
  // text.  A negative length would mean "extended", so keep this short.
  const clientCutText = (text) => {
    const t = new TextEncoder().encode(text);
    const out = new Uint8Array(8 + t.length);
    out[0] = 6;
    out.set(be32(t.length), 4);
    out.set(t, 8);
    return out;
  };

  tap.clientCutText = clientCutText;

  // push raw RFB bytes into the client's stream: the relay forwards them to
  // the X server as if the platform's client had sent them
  tap.send = (bytes) => {
    if (!vncSocket) throw new Error('no RFB socket seen yet');
    const u = bytes instanceof Uint8Array ? bytes : Uint8Array.from(bytes);
    vncSocket.send(JSON.stringify({type: 'VNC_DATA', data: toB64(u)}));
    return u.length;
  };

  tap.selftest = () => {
    const hex = (b) => Array.from(b).map((x) => x.toString(16).padStart(2, '0')).join(' ');
    const want = '06 00 00 00 00 00 00 02 41 42';
    const got = hex(clientCutText('AB'));
    return {ok: got === want, got, want};
  };
})();
