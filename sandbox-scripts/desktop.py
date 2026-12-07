"""JuiceMind graphics-container desktop bootstrap (v6).

Root causes confirmed from live bwrap line:
- `--ro-bind /root/.fluxbox/apps-maximized /root/.fluxbox/apps`
- `--ro-bind /root/.fluxbox/init /root/.fluxbox/init`
Both are read-only bind-mounts -> EROFS / "Device or resource busy" forever.
Fix stays: `fluxbox -rc /tmp/fb/init` (tmpfs, writable).

v6 changes vs v5:
- no `ss` (not installed, killed probe), no pkill race guesswork
- verify X with xdpyinfo before AND after pkill
- 3s wait, log fluxbox stderr to /tmp/fb/fluxbox.log
- single-run desktop: rc + menu + xterm + keepalive
"""
import os
import subprocess
import time

DISPLAY = ":1"
FB = "/tmp/fb"
env = os.environ.copy()
env["DISPLAY"] = DISPLAY


def run(cmd, timeout=8):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
        print("$", " ".join(cmd), "->", r.returncode, (r.stdout or "")[:400])
        if r.stderr:
            print("  stderr:", r.stderr[:400])
        return r
    except Exception as e:
        print("ERR", cmd, e)
        return None


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    print("wrote", path)


def main():
    write(os.path.join(FB, "init"), """session.screen0.placement: TopLeft
session.screen0.focusNewWindows: true
session.screen0.defaultDeco: NORMAL
session.screen0.focusModel: ClickToFocus
session.screen0.autoRaise: false
session.screen0.fullMaximization: False
session.screen0.workspaces: 4
session.screen0.toolbar.visible: true
session.screen0.toolbar.enabled: true
session.screen0.toolbar.autoHide: false
session.screen0.toolbar.placement: BottomCenter
session.screen0.toolbar.widthPercent: 100
session.appsFile: /tmp/fb/apps
session.menuFile: /tmp/fb/menu
session.keyFile: /tmp/fb/keys
""")
    write(os.path.join(FB, "menu"), "[begin] (Fluxbox)\n  [exec] (xterm) {xterm} <>\n  [workspaces] (Workspaces)\n  [reconfig] (Reconfigure)\n  [restart] (Restart)\n[end]\n")
    write(os.path.join(FB, "apps"), "")
    write(os.path.join(FB, "keys"), "Mod1 Tab :NextWindow\n")
    run(["xdpyinfo"])
    run(["pgrep", "-a", "fluxbox"])
    run(["pkill", "fluxbox"])
    time.sleep(3)
    run(["xdpyinfo"])
    log = open("/tmp/fb/fluxbox.log", "w")
    subprocess.Popen(["fluxbox", "-rc", os.path.join(FB, "init"),
                      "-display", DISPLAY], env=env, stdout=log, stderr=subprocess.STDOUT)
    time.sleep(3)
    run(["pgrep", "-a", "fluxbox"])
    run(["cat", "/tmp/fb/fluxbox.log"])
    run(["xsetroot", "-solid", "#2e6b9e"])
    subprocess.Popen(["xterm"], env=env)
    print("desktop v6 up")
    while True:
        time.sleep(10)


if __name__ == "__main__":
    main()
