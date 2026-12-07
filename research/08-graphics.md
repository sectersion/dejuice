# Graphics display - SANITIZED

## Endpoint
wss://code-runner-graphics.juicemind.com/
query: language, filename, projectId, maximizeWindows=true, enableGraphics=true, ticket=<mintTicket-JWT>

## Protocol
- client to server: VNC_DATA with base64 RFB, plus TERMINAL_RESIZE cols rows
- pointer: 6 bytes 05 mask xhi xlo yhi ylo, mask 00 move 01 left-down
- example down at 339,487 is BQABUwHn, up is same coords with mask 00
- key events expected as 04 down pad keysym (8 bytes), not yet captured
- separate host from code-runner, same ticket flow via codeRun.mintTicket

## Notes
- turtle and javaswing need enableGraphics=true path, plain code-runner has no display
- next: decode one VNC_DATA payload, check if raw RFB or JSON-wrapped input
- do not commit tickets or projectIds
