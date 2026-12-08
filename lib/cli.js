#!/usr/bin/env node
// Usage: JUICEMIND_TOKEN=... node lib/cli.js run --ideId <uuid> [--mangled <pid>] [--lang python] [--file main.py]
const juice = require('./juice');

async function main() {
  const cmd = process.argv[2];
  if (cmd === 'run') {
    const get = (k, d) => {
      const i = process.argv.indexOf(`--${k}`);
      return i === -1 ? d : process.argv[i + 1];
    };
    const ideId = get('ideId');
    if (!ideId) throw new Error('missing --ideId');
    const ticket = await juice.mintTicket(ideId);
    console.log('ticket:', ticket.slice(0, 60) + '...');
    const url = juice.runnerUrl({
      language: get('lang', 'python'),
      filename: get('file', 'main.py'),
      projectId: get('mangled', ideId),
      ticket,
    });
    console.log('ws:', url.slice(0, 120) + '...');
    const out = await juice.runCode({ url, timeoutMs: Number(get('timeout', 15000)) });
    console.log('--- output ---');
    console.log(out);
  } else if (cmd === 'getFile') {
    const get = (k, d) => {
      const i = process.argv.indexOf(`--${k}`);
      return i === -1 ? d : process.argv[i + 1];
    };
    console.log(await juice.getFile(get('ideId'), get('file', 'main.py')));
  } else {
    console.log('commands: run, getFile');
  }
}

main().catch((e) => { console.error(e); process.exit(1); });
