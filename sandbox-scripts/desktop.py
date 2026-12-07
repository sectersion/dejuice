"""JuiceMind graphics-container desktop bootstrap (v2).

Findings from live graphics probe (2026-12-07):
- code-runner-graphics.juicemind.com + enableGraphics=true works, VNC RFB 003.008 live
- fluxbox already running (pid 52, `fluxbox -display :1`), DISPLAY=:1
- NO Xvnc process (Xtigervnc likely), NO tint2/lxpanel/xfce4-panel/pcmanfm/firefox
- xterm present at /usr/bin/xterm, /opt/xstartup exists
- fluxbox toolbar = built-in appbar (no extra panel needed)

v2: keep fluxbox, ensure toolbar visible, launch xterm + file manager if found,
    dump full process list + xstartup for next iteration.
"""
import os
import shutil
import subprocess
import time

DISPLAY = ":1"
env = os.environ.copy()
env["DISPLAY"] = DISPLAY


def sh(cmd, timeout=8):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
        out = (r.stdout or "")[:3000]
        print("$", " ".join(cmd), "->", r.returncode)
        print(out)
        if r.stderr:
            print("  stderr:", r.stderr[:500])
        return r.returncode, out
    except Exception as e:
        print("$", " ".join(cmd), "ERR", str(e)[:200])
        return -1, ""


def main():
    sh(["ps", "aux"])
    sh(["cat", "/opt/xstartup"])
    sh(["ls", "-la", os.path.expanduser("~/.fluxbox/")])
    sh(["cat", os.path.expanduser("~/.fluxbox/init")])
    sh(["cat", os.path.expanduser("~/.fluxbox/toolbar")])
    sh(["which", "thunar"], )
    sh(["which", "nautilus"])
    sh(["which", "chromium"])
    sh(["which", "google-chrome"])
    sh(["which", "geany"])
    sh(["which", "mousepad"])
    sh(["apt", "list", "--installed"])

    # fluxbox toolbar is the appbar - restart to be safe
    code, _ = sh(["pgrep", "-a", "fluxbox"])
    if code != 0:
        subprocess.Popen(["fluxbox"], env=env)
        time.sleep(2)

    subprocess.Popen(["xterm"], env=env)
    print("desktop v2 up")
    while True:
        time.sleep(10)


if __name__ == "__main__":
    main()
