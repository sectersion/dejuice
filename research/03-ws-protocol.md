# Code-runner WS protocol - SANITIZED

## Handshake
- URL: wss://code-runner.juicemind.com with language, filename, projectId, ticket
- Response 101, subprotocol binary, permessage-deflate
- Ticket is short-lived from codeRun.mintTicket, single use

## Modes
- language=python filename=main.py -> runs python file on connect
- language=shell_runner -> raw shell, prompt ~/JuiceMind/project, same TERMINAL_DATA / TERMINAL_MESSAGE framing
- both use same mintTicket + code-runner host, only query params differ

## Hypothesis
- Terminal is pty over WS using JSON frames with type field
- Need full run: clear Messages, press Run, export all frames in order
- Look for RUN, EXEC, START, INPUT frames client to server, and EXIT frame at end

## Next
- Capture stdin test: program with input() and see what frame sends input
- Capture file sync: does WS send file content or does runner pull from filestore
- Build python websockets client that replays handshake plus resize then reads messages
