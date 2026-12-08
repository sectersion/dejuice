# Subrunner summary

One-line: what the runner process inside the container actually does — how it picks a command per language, how it feeds stdin, when it uses a pty — described behaviourally, without reproducing the platform's source.

Why it matters: the runner is the piece that turns `language`/`filename`/`stdin` into a process. Knowing whether a language gets a pty or a plain pipe decides whether your automation should send keystrokes or a script, and whether output is line-buffered.

## Source handling

The runner bundle is mounted read-only at `/root/runner` (from `/app/subrunner/dist`) and is executed as `node /root/runner/subrunner.cjs`. It is platform code.

**Constraint:** this file describes the runner's *behaviour* only. The full contents of `subrunner.cjs` are not committed to this repository — a public copy of the vendor's file would be a redistribution problem. Everything below was learned by reading that file inside **our own** sandbox container and by observing the runner's effects from outside it. Only short fragments (identifier lists, one command string) are quoted.

## Languages

The runner's language enum (identifier list only):

```
python, blockpython, pythonturtle, java, javaswing, kareljrobot,
cplusplus, c, csharp, nodejs, deno, shell_runner
```

**verified** — an unknown value is rejected at the socket level: connecting with `language=cobol` yields one frame `{"type":"TERMINAL_MESSAGE","message":"Unsupported language\r\r\n"}` and the socket closes.

## Command construction

Behavioural summary, read from the source in our container (2026-12-06) and confirmed where possible from the outside:

| Language | Command shape | Notes |
|---|---|---|
| `python` | `python <filename>` | debug variant attaches `debugpy` on `:5678` |
| `blockpython`, `pythonturtle` | python entry point with extra shims | `PYTHONPATH` also carries `/usr/local/lib/juicemind-pyshims` |
| `java`, `javaswing`, `kareljrobot` | `javac` into `/tmp/compiled-files`, then `java` | debug mode adds JDWP `:5005` plus a node debug server on `:5678`; test runs use junit |
| `cplusplus` | `g++` → `/tmp/main`, then exec | |
| `c` | `gcc` → `/tmp/main`, then exec | |
| `csharp` | `dotnet run` | image has .NET 10.0.115 |
| `nodejs` | `node <filename>` | |
| `deno` | `deno run` with `DENO_DIR=/tmp/deno` | flags seen: `--no-remote`, `--no-npm`, `--allow-read`/`--allow-write` scoped to `.` and `/tmp`, `--allow-env` |
| `shell_runner` (interactive) | `exec bash` with a generated rcfile | rcfile is written to `/tmp/cyber_bashrc` — **verified** live, see below |
| `shell_runner` (command mode) | a base64 blob piped to `bash` | matches the `runconf.command` field |

**verified** — the generated rcfile, read from `/tmp/cyber_bashrc` in a live plain container on 2026-12-07:

```sh
export PS1='\[\033[1;34m\]\w\[\033[0m\]\$ '
export TERM=xterm-256color
export CLICOLOR=1
alias ls='ls --color=auto'
alias grep='grep --color=auto'
```

That `PS1` is exactly the `\u001b[1;34m~/JuiceMind/project\u001b[0m$ ` prompt seen in the socket frames.

## Runtime configuration

The runner reads `/tmp/runconf.json` (read-only bind of `/tmp/runconf_<runHash>.json`). Fields observed:

| Field | Type | Meaning |
|---|---|---|
| `runHash` | string | per-run id, also the `/unixdir/<runHash>` directory name |
| `projectId` | string | backend project id (non-UUID form) |
| `filename` | string | entry file |
| `language` | string | enum value above |
| `extraFiles` | array | files layered into the run |
| `stdin` | string \| null | pre-fed stdin for headless runs |
| `executionMode` | string | `interactive` observed live; a batch mode exists |
| `command` | string \| null | shell command to run instead of the default |
| `debugMode` | bool | |
| `graphicsMode` | bool | true only on the graphics host — **verified** live (plain container: `false`) |
| `batchMode` | bool | present in the schema, **absent** from the live interactive runconf |

**verified** — a live interactive `shell_runner` runconf, verbatim:

```json
{"runHash":"8pKqYX","projectId":"j6d0282b04a0-b0389-405b0-9a0c08-470118b08763d0","filename":"main.py","language":"shell_runner","extraFiles":[],"stdin":null,"executionMode":"interactive","command":null,"debugMode":false,"graphicsMode":false}
```

## pty vs pipe

Behavioural summary read from the source (2026-12-06):

- Interactive mode allocates a **pty** (node-pty) and the socket's `TERMINAL_DATA` frames are written to it raw; `TERMINAL_RESIZE` is forwarded through the broker socket (`JM_MESSAGING_SOCKET`, `watch_resize`).
- Batch mode spawns `bash` **without** a pty and sets `PYTHONUNBUFFERED=1`; batch stdin disables the terminal echo with `stty -echo`.
- Stdin is written as a bulk write plus a trailing newline, **except** for `nodejs`/`deno`, which are fed character by character with a ~5 ms delay.
- Test runs copy the project to `/tmp/tests` and then layer `extraFiles` on top.

**verified** — the interactive path really is a pty: the socket echoes what we type and newlines come back as `\r\r\n`, which is pty echo plus the runner's own newline. See [03-ws-protocol.md](03-ws-protocol.md).

**inferred** — that `batchMode` is the intended headless entry point. The source has a `batchMode` field and a `stdin` field that only make sense in a non-interactive run, and `executionMode` distinguishes the two; but no HTTP route that submits a runconf was ever observed, so the batch path may be reachable only from the vendor's own test runner.

## Toolchain reality check

**verified** inside the container (2026-12-07): Python 3.10.12, OpenJDK 17.0.21.1 (arm64 build), Node v22.23.5, .NET 10.0.115, and `PYTHONPATH=/usr/local/lib/juicemind-pyshims` containing exactly one file, `webbrowser.py` (2 310 bytes). The "python shims" are a single browser-opening shim, not a broad shim directory.

## Implications for automation

1. **Interactive mode is a pty wrapper.** Anything you can type in the browser terminal you can type over the socket — including a whole base64-encoded script, which is what `tools/gshell.js` does.
2. **Batch mode is the headless path** (`runconf.batchMode` + `runconf.stdin`), but the route that creates it is unknown. Until it is found, the WS-with-pty path is the only usable one.
3. **The runner pulls the source itself.** The socket carries no file content; the runner reads `/tmp/runconf.json` and fetches the project from the filestore. That is why writing a file through the API ([12-fileio.md](12-fileio.md)) is enough to change what runs.
4. **Each connection is a fresh container**, so the runner's `/tmp` state does not survive between runs.

## Evidence

**verified** — from the outside, on 2026-12-07: language enum rejection, `runconf.json` contents and field set, `graphicsMode` true/false split, the `/tmp/cyber_bashrc` rcfile, toolchain versions, and the pty echo behaviour.

**verified** — from the inside, on 2026-12-06: the language enum, the per-language command construction, the debug-port choices, the deno permission flags, the pty/batch split, and the stdin write strategy. These came from reading the runner source in our own container; they are reproduced here as behaviour only.

**inferred** — the mapping "language → interpreter" for the languages that were not exercised live (`blockpython`, `kareljrobot`, `csharp`, `deno`, `java*`). They come from the source read, not from an observed run.

## Reproduce

```
node tools/gshell.js "cat /tmp/runconf.json" "python3 -V" "java -version" "node -v" "dotnet --version"
```

That runs the commands in the graphics container and prints the output between the `<<<GSHELL_BEGIN>>>` / `<<<GSHELL_END>>>` markers.

For a plain container (no X stack), use `language=shell_runner` over `code-runner.juicemind.com` as shown in [04-container.md](04-container.md).

## Gotchas

- **Do not copy `/root/runner/subrunner.cjs` into this repo.** It is vendor code. Summarise behaviour; quote identifiers.
- **The runner is the only thing that knows the language semantics.** `filename` is interpreted by the runner, not by the backend — the backend never sees it.
- **`extraFiles` and `stdin` are `null`/empty in every interactive run we produced**, so they cannot be set from the socket.
- **`graphicsMode` is a property of the host, not of the language.** A turtle program on the plain host has no `DISPLAY`; see [08-graphics.md](08-graphics.md).
- **Node and Deno get per-character stdin.** A long batch of input sent as one write may not arrive intact for those two languages.

## Open questions

- Whether a batch/test-run route exists (`batchMode=true`, `executionMode=batch`) and what it is called.
- What `extraFiles` is used for in practice (multi-file projects, test fixtures).
- The debug-mode wiring end to end: the debug server on `:5678` is advertised by the runner but the browser side of that protocol was never captured.
- Whether `command` is ever populated for a non-shell language.
- Whether `shell_runner` command mode (base64 → bash) is reachable from the socket or only from an internal caller.

## See also

- [02-run-flow.md](02-run-flow.md) — how a run is started
- [03-ws-protocol.md](03-ws-protocol.md) — the socket that drives the runner
- [04-container.md](04-container.md) — the sandbox the runner runs in
- [08-graphics.md](08-graphics.md) — `graphicsMode` and the graphics host
- [16-runner-protocol.md](16-runner-protocol.md) — the live intercept this was expanded from
