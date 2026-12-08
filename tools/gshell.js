#!/usr/bin/env node
// Run shell commands inside the JuiceMind graphics container (own sandbox only).
// The graphics runner gives a real PTY, so this is a fast feedback loop for
// desktop/X work -- no need to paste scripts into the web IDE.
//
// Usage:
//   JUICEMIND_TOKEN=... JUICEMIND_IDE_ID=... node tools/gshell.js "cmd" ["cmd" ...]
//   node tools/gshell.js --file script.sh
//   node tools/gshell.js --multi 2 --file script.sh   # N concurrent containers
//
// Commands are delivered as ONE base64 blob written to /tmp/probe.sh, so shell
// quoting and multi-line scripts survive intact. The runner's PTY handles a
// single TERMINAL_DATA frame reliably; several frames get mangled.
//
// Each WS connection gets its OWN container (verified: unixdir id + pid 1
// differ per connection), so anything that must persist has to be built and
// used inside a single run.
const WebSocket = require('ws');
const fs = require('fs');
const crypto = require('crypto');
const zlib = require('zlib');

const GRAPHICS = 'wss://code-runner-graphics.juicemind.com/';
const ANSI = /\x1b\[[0-9;?]*[a-zA-Z]|\x1b\][^\x07]*\x07/g;
// Built at runtime so the literal never appears in the echoed command line
// (the PTY echoes what we type, which would false-trigger the sentinel).
const SENTINEL = '__GSHELL_' + crypto.randomBytes(6).toString('hex');
const BEGIN = '<<<GSHELL_BEGIN>>>';
const END = '<<<GSHELL_END>>>';

function mint(ideId, token) {
  const url = `https://ide.juicemind.com/trpc/codeRun.mintTicket?batch=1`;
  return fetch(url, {
    method: 'POST',
    headers: { 'content-type': 'application/json', Authorization: `Bearer ${token}` },
    body: JSON.stringify({ 0: { ideId } }),
  }).then(async (r) => {
    if (!r.ok) throw new Error(`mintTicket ${r.status} ${(await r.text()).slice(0, 300)}`);
    const j = await r.json();
    return j[0].result.data.ticket;
  });
}

function run({ ticket, ideId, commands, timeoutMs }) {
  const q = new URLSearchParams({
    language: 'shell_runner', filename: 'main.py', projectId: ideId,
    maximizeWindows: 'true', enableGraphics: 'true', ticket,
  });
  const ws = new WebSocket(`${GRAPHICS}?${q}`, { maxPayload: 1 << 24 });

  const script = `echo '${BEGIN}'\n${commands.join('\n')}\necho '${END}'\necho ${SENTINEL}\n`;
  // The tty reads one canonical line: past 4096 bytes the extra input is
  // dropped, so a long script arrives truncated and never runs.  gzip keeps
  // the encoded line short enough to survive.
  const b64 = zlib.gzipSync(Buffer.from(script, 'utf8')).toString('base64');
  const cmd = `echo ${b64} | base64 -d | gzip -d > /tmp/probe.sh; bash /tmp/probe.sh 2>&1`;

  return new Promise((resolve) => {
    let out = '';
    let done = false;
    let vnc = 0;
    const t0 = Date.now();
    const finish = () => {
      if (done) return;
      done = true;
      try { ws.close(); } catch {}
      const clean = out.replace(ANSI, '');
      const a = clean.indexOf(BEGIN);
      const b = clean.indexOf(END);
      const body = a >= 0 && b > a ? clean.slice(a + BEGIN.length, b) : clean;
      resolve(`${body}\n[vnc frames: ${vnc} over ${((Date.now() - t0) / 1000).toFixed(1)}s]\n`);
    };
    ws.on('open', () => {
      ws.send(JSON.stringify({ type: 'TERMINAL_RESIZE', action: 'resize', cols: 220, rows: 80 }));
      // Give the shell a moment to paint its prompt before typing.
      setTimeout(() => ws.send(JSON.stringify({ type: 'TERMINAL_DATA', data: cmd + '\n' })), 2500);
    });
    ws.on('message', (d) => {
      const s = String(d);
      if (!s.startsWith('{')) return;
      try {
        const j = JSON.parse(s);
        if (j.type === 'TERMINAL_MESSAGE') out += j.message;
        if (j.type === 'VNC_DATA') {
          vnc++;
          if (vnc % 15 === 0) {
            process.stderr.write(`[vnc ${vnc} @${((Date.now() - t0) / 1000).toFixed(1)}s]\n`);
          }
        }
        if (out.includes(SENTINEL)) finish();
      } catch {}
    });
    ws.on('error', (e) => { out += `\nERR ${e}\n`; finish(); });
    setTimeout(() => { out += `\nTIMEOUT after ${timeoutMs}ms\n`; finish(); }, timeoutMs);
  });
}

async function main() {
  const token = process.env.JUICEMIND_TOKEN;
  const ideId = process.env.JUICEMIND_IDE_ID;
  if (!token || !ideId) throw new Error('set JUICEMIND_TOKEN and JUICEMIND_IDE_ID');
  let n = 1;
  let timeoutMs = 90000;
  let rest = process.argv.slice(2);
  if (rest[0] === '--multi') { n = parseInt(rest[1], 10); rest = rest.slice(2); }
  // Unpacking the debs and starting the desktop takes longer than a
  // one-line probe; --timeout raises the ceiling.
  if (rest[0] === '--timeout') { timeoutMs = parseInt(rest[1], 10); rest = rest.slice(2); }
  const commands = rest[0] === '--file'
    ? fs.readFileSync(rest[1], 'utf8').split('\n')
    : rest;

  const outs = await Promise.all(
    Array.from({ length: n }, async () =>
      run({ ticket: await mint(ideId, token), ideId, commands, timeoutMs })),
  );
  outs.forEach((o, i) => {
    process.stdout.write(n > 1 ? `\n===== container ${i} =====\n${o}\n` : o);
  });
}

main().catch((e) => { console.error(e); process.exit(1); });
