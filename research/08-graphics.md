# Graphics display - SANITIZED

## Endpoint
wss://code-runner-graphics.juicemind.com/
query: language, filename, projectId, maximizeWindows=true, enableGraphics=true, ticket=<mintTicket-JWT>

## Protocol
- client to server: VNC_DATA with base64 data frames, plus TERMINAL_RESIZE cols rows
- VNC payload is base64, likely RFB / noVNC clipboard or input events
- separate host from code-runner, same ticket flow via codeRun.mintTicket

## Notes
- turtle and javaswing need enableGraphics=true path, plain code-runner has no display
- next: decode one VNC_DATA payload, check if raw RFB or JSON-wrapped input
- do not commit tickets or projectIds
