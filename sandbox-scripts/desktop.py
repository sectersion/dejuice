"""JuiceMind graphics-container desktop bootstrap (v5).

v4 failure: new `fluxbox -rc /tmp/fb/init` said "Couldn't connect to XServer:1"
even though xdpyinfo proves :1 works (X.Org 1.21.1.4, socket /tmp/.X11-unix/X1).
Likely cause: pkill -> immediate restart races lock / XAUTHORITY, or stale
fluxbox lock. v5: verify X first, longer wait, capture fluxbox stderr to file.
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
session.screen0.maxDisableMove: false
session.screen0.maxDisableResize: false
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
    run(["pgrep", "-a", "fluxbox"])
    run(["xdpyinfo"])
    log = open("/tmp/fb/fluxbox.log", "w")
    p = subprocess.Popen(["fluxbox", "-rc", os.path.join(FB, "init"),
                          "-display", DISPLAY], env=env, stdout=log, stderr=subprocess.STDOUT)
    time.sleep(3)
    print("fluxbox poll:", p.poll())
    run(["pgrep", "-a", "fluxbox"])
    run(["cat", "/tmp/fb/fluxbox.log"])
    run(["xsetroot", "-solid", "#2e6b9e"])
    subprocess.Popen(["xterm"], env=env)
    print("desktop v5 up")
    while True:
        time.sleep(10)


if __name__ == "__main__":
    main()
