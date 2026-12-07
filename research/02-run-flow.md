# Run flow - SANITIZED
Tokens stripped. Do not commit raw HAR.

## Sequence
1. POST ide.juicemind.com/trpc/codeRun.mintTicket body ideId -> ticket
2. WS connect wss://code-runner.juicemind.com with language, filename, projectId, ticket
3. POST play/api/users/trpc/app.sync event type code_run kind run
4. WS frames carry stdin/stdout (need WS capture next)

## To capture next
- DevTools WS tab, click code-runner, Messages, export frames
- Also GET response bodies for mintTicket and fetchFileSystem (local only)
