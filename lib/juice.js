const fetch = require('node-fetch');
const WebSocket = require('ws');

const IDE = 'https://ide.juicemind.com/trpc';

function token() {
  const t = process.env.JUICEMIND_TOKEN;
  if (!t) throw new Error('Set JUICEMIND_TOKEN (Firebase idToken) in env');
  return t;
}

async function trpcGet(routes, inputs) {
  const packed = Object.fromEntries(inputs.map((v, i) => [i, v]));
  const url = `${IDE}/${routes}?batch=1&input=` + encodeURIComponent(JSON.stringify(packed));
  const r = await fetch(url, { headers: { Authorization: `Bearer ${token()}` } });
  if (!r.ok) throw new Error(`GET ${routes} ${r.status} ${(await r.text()).slice(0,300)}`);
  return r.json();
}

async function trpcPost(route, input) {
  const r = await fetch(`${IDE}/${route}?batch=1`, {
    method: 'POST',
    headers: { 'content-type': 'application/json', Authorization: `Bearer ${token()}` },
    body: JSON.stringify({ 0: input }),
  });
  if (!r.ok) throw new Error(`POST ${route} ${r.status} ${(await r.text()).slice(0,300)}`);
  return r.json();
}

async function getFile(ideId, filepath) {
  const j = await trpcGet('fileOperations.getFile', [{ ideId, filepath }]);
  return j[0].result.data;
}

async function getCollabState(ideId, filepath) {
  const j = await trpcGet('collab.getState', [{ id: `${ideId}_${filepath}` }]);
  return j[0].result.data.teamsFilesItem;
}

async function fetchFileSystem(ideId) {
  const j = await trpcGet('fileOperations.fetchFileSystem', [{ ideId }]);
  return j[0].result.data;
}

async function mintTicket(ideId) {
  const j = await trpcPost('codeRun.mintTicket', { ideId });
  return j[0].result.data.ticket;
}

// projectId sent to WS is the mangled form observed live (pass --mangled explicitly).
// e.g. bf0e20a5-... -> jb0f00e0... (mapping captured from browser hook, not derived).
function runnerUrl({ language, filename, projectId, mangledProjectId, ticket }) {
  const pid = mangledProjectId || projectId;
  const q = new URLSearchParams({ language, filename, projectId: pid, maximizeWindows: 'true', ticket });
  return `wss://code-runner.juicemind.com/?${q}`;
}

function runCode({ url, timeoutMs = 15000, onMessage } = {}) {
  return new Promise((resolve, reject) => {
    const ws = new WebSocket(url, { maxPayload: 1 << 20 });
    let buf = '';
    const to = setTimeout(() => { try { ws.close(); } catch {} resolve(buf); }, timeoutMs);
    ws.on('open', () => {
      ws.send(JSON.stringify({ type: 'TERMINAL_RESIZE', action: 'resize', cols: 80, rows: 24 }));
    });
    ws.on('message', (d) => {
      try {
        const j = JSON.parse(String(d));
        if (j.type === 'TERMINAL_MESSAGE') {
          buf += j.message;
          if (onMessage) onMessage(j.message, buf);
        }
      } catch { buf += String(d); }
    });
    ws.on('error', (e) => { clearTimeout(to); reject(e); });
    ws.on('close', () => { clearTimeout(to); resolve(buf); });
  });
}

async function runFile({ ideId, mangledProjectId, language = 'python', filename = 'main.py', timeoutMs } = {}) {
  const ticket = await mintTicket(ideId);
  const url = runnerUrl({ language, filename, projectId: ideId, mangledProjectId, ticket });
  return runCode({ url, timeoutMs });
}

module.exports = { IDE, trpcGet, trpcPost, getFile, getCollabState, fetchFileSystem, mintTicket, runnerUrl, runCode, runFile };
