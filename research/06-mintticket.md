# mintTicket - SANITIZED

## Request
POST https://ide.juicemind.com/trpc/codeRun.mintTicket?batch=1
Body: {"0": {"ideId": "<project-uuid>"}}
Auth: Bearer <Firebase_ID_TOKEN>

## Response
{"result": {"data": {"ticket": "<short-lived-JWT>"}}}

## Notes
- ideId equals projectId in captures so far
- ticket goes into code-runner WS query as ticket param
- single use, expires fast, do not commit values
