"""dejuice client scaffold - own account only, token via env."""
import os
import json
import urllib.request
import urllib.parse

IDE = "https://ide.juicemind.com/trpc"
RUNNER = "https://juicemind-sandbox-prod-1043717487308.us-central1.run.app/trpc"

def trpc_get(base, routes, inputs, token):
    packed = {str(i): v for i, v in enumerate(inputs)}
    q = urllib.parse.quote(json.dumps(packed))
    sep = chr(38)
    url = base + "/" + routes + "?batch=1" + sep + "input=" + q
    req = urllib.request.Request(url, headers={"Authorization": "Bearer " + token})
    with urllib.request.urlopen(req) as r:
        return json.load(r)

def mint_ticket(ide_id, token):
    return trpc_post(IDE, "codeRun.mintTicket", [{"ideId": ide_id}], token)

def build_runner_url(language, filename, project_id, ticket):
    q = urllib.parse.urlencode({"language": language, "filename": filename, "projectId": project_id, "maximizeWindows": "true", "ticket": ticket})
    return "wss://code-runner.juicemind.com/?" + q

# WS protocol (from captures):
# - send {"type":"TERMINAL_RESIZE","action":"resize","cols":72,"rows":32}
# - send stdin as {"type":"TERMINAL_DATA","data": char} per keystroke, "\r" for Enter
# - recv {"type":"TERMINAL_MESSAGE","message": chunk} -> append to output
