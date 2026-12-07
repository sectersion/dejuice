# fileOperations.fetchFileSystem - SANITIZED

## Request
GET https://ide.juicemind.com/trpc/fileOperations.fetchFileSystem?batch=1
input {"0": {"ideId": "<project-uuid>"}}

## Response
{"result": {"data": {"success": true, "fileSystem": [{"type": "file", "name": "main.py", "isSynced": true, "version": 0, "updatedAt": 0}]}}}

## Notes
- version and updatedAt are floats, used for sync polling
- pair with filestoreSync.checkForNewerEditsInFilestore for dirty check
- content itself not here, need file read route next
