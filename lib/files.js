const { trpcGet, trpcPost } = require('./juice');

async function listFiles(ideId) {
  const j = await trpcGet('fileOperations.fetchFileSystem', [{ ideId }]);
  return j[0].result.data;
}

async function readFile(ideId, filepath) {
  const j = await trpcGet('fileOperations.getFile', [{ ideId, filepath }]);
  return j[0].result.data; // {content, version, contentType}
}

async function createFile(ideId, filename, path = '', content = undefined) {
  // path must be '' (not '/'), content param accepted but ignored (new file starts empty in collab)
  const j = await trpcPost('fileOperations.addFile', { ideId, filename, path, ...(content !== undefined ? { content } : {}) });
  return j[0].result.data;
}

async function deleteFile(ideId, filepath) {
  const j = await trpcPost('fileOperations.removeFile', { ideId, filepath });
  return j[0].result.data;
}

async function mkdir(ideId, dirpath) {
  const j = await trpcPost('fileOperations.addDir', { ideId, dirpath });
  return j[0].result.data;
}

async function rmdir(ideId, dirpath) {
  const j = await trpcPost('fileOperations.removeDir', { ideId, dirpath });
  return j[0].result.data;
}

async function moveFile(ideId, fromPath, toPath) {
  const j = await trpcPost('fileOperations.move', { ideId, fromPath, toPath });
  return j[0].result.data;
}

async function getCollabDoc(ideId, filepath) {
  const j = await trpcGet('collab.getState', [{ id: `${ideId}_${filepath}` }]);
  return j[0].result.data.teamsFilesItem; // {editorState:{doc,version}, version} or null if never opened
}

// Full-replace write via collab.applyTransforms.
// changes JSON = [[docLength, ...newText.split('\n')]] (delete-all + insert lines).
// newText must end with '\n' so split gives trailing '' (CodeMirror line format).
async function writeFile(ideId, filepath, content) {
  if (!content.endsWith('\n')) content += '\n';
  for (let attempt = 0; attempt < 5; attempt++) {
    const doc = await getCollabDoc(ideId, filepath);
    if (!doc) throw new Error(`no collab doc for ${filepath} (open it in UI once first)`);
    const version = doc.version;
    const oldLen = doc.editorState.doc.length;
    const changes = [[oldLen, ...content.split('\n')]];
    try {
      const j = await trpcPost('collab.applyTransforms', {
        ideId, version, operationalTransformsJson: [{ effects: [], clientID: '7', changes }], filepath,
      });
      return j[0].result.data;
    } catch (e) {
      if (String(e).includes('409') || String(e).includes('Version mismatch')) continue;
      throw e;
    }
  }
  throw new Error('writeFile: version conflict loop');
}

module.exports = { listFiles, readFile, createFile, deleteFile, mkdir, rmdir, moveFile, getCollabDoc, writeFile };
