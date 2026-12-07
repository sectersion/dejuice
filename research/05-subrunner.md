# Subrunner summary - no proprietary code reproduced

Source observed at /root/runner/subrunner.cjs inside own sandbox.
Do not commit full file contents, public repo would be DMCA risk.

## Languages (enum)
python, blockpython, pythonturtle, java, javaswing, kareljrobot, cplusplus, c, csharp, nodejs, deno, shell_runner

## Command builder (behavioral)
- python: python filename, debug via debugpy :5678
- java family: javac to /tmp/compiled-files then java, junit for tests, JDWP 5005 + node debug server 5678 in debug
- cpp/c: g++ / gcc to /tmp/main then exec
- csharp: dotnet run
- nodejs: node filename
- deno: DENO_DIR=/tmp/deno, no-remote no-npm, allow-read/write .,/tmp, allow-env
- shell_runner interactive: exec bash with custom rcfile, colored prompt
- shell_runner command mode: base64 command piped to bash

## Runtime
- conf from /tmp/runconf.json: filename, language, projectId, extraFiles, stdin, executionMode, command, debugMode, graphicsMode, batchMode
- tests copy project to /tmp/tests then layer extraFiles
- pty via node-pty, raw stdin passthrough, resize via broker socket JM_MESSAGING_SOCKET watch_resize
- batchMode spawns bash without pty, PYTHONUNBUFFERED=1
- stdin: bulk write plus newline, except node/deno typed char by char with 5ms delay
- batch stdin disables echo via stty -echo

## Implications for automation
- batchMode plus stdin field in runconf is the headless path, WS interactive is just pty wrapper
- look for trpc route that submits runconf with batchMode=true rather than driving WS keystrokes
- next: capture test-run or submit flow to find batch endpoint
