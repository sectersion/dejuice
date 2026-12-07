# File IO - SANITIZED, in progress

## List
- fetchFileSystem returns name type isSynced version updatedAt
- seen: main.py plus images.png after upload, versions are float timestamps

## Upload observed
- OPTIONS https://ide.juicemind.com/upload/file?ideId=<id>&path=%2F&filename=<name>
- so POST same URL carries bytes, auth via Bearer, preflight first
- need POST row: Content-Type plus body kind (raw octet vs multipart)
