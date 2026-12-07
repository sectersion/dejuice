"""Upload canary using your own token. Token stays in env, never committed.
Usage (PowerShell, local machine only):
  $env:JUICEMIND_ID_TOKEN="<paste Firebase ID token here, do not commit>"
  $env:JUICEMIND_IDE_ID="<your sandbox uuid>"
  python tools/upload_test.py
"""
import os
import urllib.request
import urllib.parse

ide = os.environ.get("JUICEMIND_IDE_ID", "")
token = os.environ.get("JUICEMIND_ID_TOKEN", "")
assert ide and token, "set JUICEMIND_IDE_ID and JUICEMIND_ID_TOKEN first"

name = "canary-local.txt"
body = b"dejuice-canary-local-001\n"
q = urllib.parse.urlencode({"ideId": ide, "path": "/", "filename": name})
url = "https://ide.juicemind.com/upload/file?" + q
req = urllib.request.Request(url, data=body, method="POST",
    headers={"Authorization": "Bearer " + token, "Content-Type": "application/octet-stream"})
with urllib.request.urlopen(req) as r:
    print(r.status, r.read()[:500])
