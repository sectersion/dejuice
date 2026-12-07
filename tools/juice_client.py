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

def trpc_post(base, route, payloads, token):
    url = base + "/" + route + "?batch=1"
    data = json.dumps({str(i): p for i, p in enumerate(payloads)}).encode()
    req = urllib.request.Request(url, data=data, headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
    with urllib.request.urlopen(req) as r:
        return json.load(r)
