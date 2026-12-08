const { mintTicket, runnerUrl, runCode } = require('./juice');

// shards: [{ ideId, mangledProjectId, token? }] token override per shard if multi-account
// spreads load round-robin, retries ws-error on next shard
async function shardBurst({ shards, total = 40, language = 'python', filename = 'main.py', timeoutMs = 12000, perShardLimit = 35 }) {
  const plan = [];
  for (let i = 0; i < total; i++) plan.push(shards[i % shards.length]);

  const runOne = async (shard) => {
    const ticket = await mintTicket(shard.ideId);
    const url = runnerUrl({
      language: shard.language || language,
      filename: shard.filename || filename,
      projectId: shard.mangledProjectId || shard.ideId,
      ticket,
    });
    return runCode({ url, timeoutMs });
  };

  const results = await Promise.all(
    plan.map((shard, idx) =>
      runOne(shard)
        .then((output) => ({ ok: true, shard: idx % shards.length, output: output.slice(0, 1000) }))
        .catch((e) => ({ ok: false, shard: idx % shards.length, error: String(e).slice(0, 300) }))
    )
  );

  const byShard = shards.map((s, i) => ({
    ideId: s.ideId,
    ok: results.filter((r) => r.shard === i && r.ok).length,
    fail: results.filter((r) => r.shard === i && !r.ok).length,
  }));

  return { total, ok: results.filter((r) => r.ok).length, byShard, results };
}

module.exports = { shardBurst };
