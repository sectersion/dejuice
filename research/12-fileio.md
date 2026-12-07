# File IO - SANITIZED, in progress

## List
- fetchFileSystem returns name type isSynced version updatedAt
- seen: main.py plus images.png after upload, versions are float timestamps

## Download observed
- GET file?id=<ideId>&path=%2F&filename=<name> -> 200 0.3kB
- need full host plus path prefix, likely ide host /file or /trpc/file
- next: right-click row Copy URL, keep host plus route, redact id and token
