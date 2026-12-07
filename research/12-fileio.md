# File IO - SANITIZED, in progress

## List
- fetchFileSystem returns name type isSynced version updatedAt
- seen: main.py plus images.png after upload, versions are float timestamps

## Upload confirmed
- POST https://ide.juicemind.com/upload/file?ideId=<id>&path=/&filename=<name>
- headers Authorization Bearer plus Content-Type application/octet-stream, raw bytes body
- response success true plus full fileSystem list, isSynced true, version float timestamp
- verified canary-local.txt appears in web FS
