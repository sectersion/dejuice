const { runCode, mintTicket, runnerUrl, getFile } = require('./juice');

async function burst({ ideId, mangledProjectId, count = 10, language = 'python', filename = 'main.py', timeoutMs = 12000 }) {
  const tickets = await Promise.all(
    [...Array(count)].map(() => mintTicket(ideId))
  );
  const results = await Promise.all(
    tickets.map((ticket) =>
      runCode({
        url: runnerUrl({ language, filename, projectId: mangledProjectId || ideId, ticket }),
        timeoutMs,
      })
        .then((output) => ({ ok: true, output: output.slice(0, 2000) }))
        .catch((e) => ({ ok: false, error: String(e).slice(0, 300) }))
    )
  );
  return {
    count,
    ok: results.filter((r) => r.ok && r.output.includes('JuiceMind') || r.ok).length,
    results,
  };
}

module.exports = { burst };
