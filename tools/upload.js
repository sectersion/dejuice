#!/usr/bin/env node
// Put a local file into the JuiceMind project, so the next run executes it.
//
// Two writes are needed, and missing either one is why an upload appears to
// have done nothing:
//   1. POST /upload/file      -- the file store.  This is what the runner reads.
//   2. collab.applyTransforms -- the collab doc.  The IDE's editor, and
//      fileOperations.getFile, read the *doc*, so a stale doc shows the old
//      code even though the store already has the new one.
//
// Usage:
//   JUICEMIND_TOKEN=... JUICEMIND_IDE_ID=... node tools/upload.js <local> [name]
const { readFileSync } = require('fs');
const { writeFile, getCollabDoc } = require('../lib/files');

(async () => {
  const token = process.env.JUICEMIND_TOKEN;
  const ideId = process.env.JUICEMIND_IDE_ID;
  if (!token || !ideId) throw new Error('set JUICEMIND_TOKEN and JUICEMIND_IDE_ID');
  const file = process.argv[2];
  if (!file) throw new Error('usage: node tools/upload.js <local> [name]');
  const name = process.argv[3] || file.split(/[\\/]/).pop();
  const body = readFileSync(file);

  const url = `https://ide.juicemind.com/upload/file?ideId=${ideId}&path=/&filename=${encodeURIComponent(name)}`;
  const r = await fetch(url, {
    method: 'POST',
    headers: { Authorization: 'Bearer ' + token, 'content-type': 'application/octet-stream' },
    body,
  });
  console.log('upload/file:', r.status, (await r.text()).slice(0, 200));
  console.log('sent bytes:', body.length);

  // The collab doc is what the IDE's editor shows.  /upload/file creates it
  // asynchronously, with the uploaded bytes, so give it a moment.
  //
  // Only for text.  A binary blob (the deb tarball) has no readable doc,
  // and calling addFile on it would empty the store copy -- which is the
  // copy the runner actually reads.
  if (body.includes(0)) {
    console.log('binary file: the store copy is what runs, no doc to update');
    return;
  }
  let doc = null;
  for (let i = 0; i < 20 && !doc; i++) {
    doc = await getCollabDoc(ideId, name);
    if (!doc) await new Promise((r) => setTimeout(r, 500));
  }
  if (!doc) {
    console.log('no collab doc for', name, '-- the store copy is what runs');
    return;
  }
  await writeFile(ideId, name, body.toString('utf8'));
  console.log('collab doc updated:', name);
})().catch((e) => { console.error(e); process.exit(1); });
