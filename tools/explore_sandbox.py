"""Own-sandbox explorer. Paste into JuiceMind main.py and Run.
Prints only non-secret host facts. Do not exfiltrate tokens or other users data.
Redacts anything looking like a ticket or bearer token in output.
"""
import os
import re
import subprocess
import socket
import time

REDACT = re.compile(r"(eyJ[A-Za-z0-9_\-]{10,}[A-Za-z0-9_\-\.=/+]*)|([Bb]earer\s+\S+)|(ticket\S{0,20}\S+)")

def safe(cmd):
    try:
        out = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=10)
        txt = (out.stdout or "") + (out.stderr or "")
        return REDACT.sub("[REDACTED]", txt[:4000])
    except Exception as e:
        return "ERR " + str(e)[:200]

print("=== whoami ===")
print(safe("whoami; id; pwd"))
print("=== env (filtered) ===")
keep = ["DISPLAY", "HOME", "USER", "SHELL", "LANG", "PYTHONPATH", "JM_MESSAGING_SOCKET", "PATH"]
for k in keep:
    print(k + "=" + str(os.environ.get(k)))
print("=== runconf (redacted) ===")
print(safe("cat /tmp/runconf.json"))
print("=== procs ===")
print(safe("ps aux | head -n 30"))
print("=== display ===")
print(safe("ls /tmp/.X11-unix/; xdpyinfo 2>&1 | head -n 10"))
print("=== fs ===")
print(safe("ls -la; ls -la /tmp | head -n 20; df -h /tmp | tail -n 2"))
print("=== net check (short timeout) ===")
print(safe("python3 -c \"import socket;socket.setdefaulttimeout(3);print(socket.getaddrinfo('example.com',443)[:1])\""))
print("=== done ===")
