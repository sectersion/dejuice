"""JuiceMind graphics-container desktop bootstrap (v3).

Live findings:
- toolbar explicitly DISABLED (visible:false enabled:false autoHide:true)
- apps file forces [Maximized]{yes} deco NONE -> kiosk single-app
- only /app/utils/x11_ready in /app/utils, no custom fluxbox_config.init content
- bwrap ro-binds Xvfb/tigervncserver/websockify/xdpyinfo/fluxbox/vncconfig/xsetroot
- DISPLAY=:1, fluxbox -display :1 running, xterm available

v3: enable toolbar (appbar), normal windows, build menu, restart fluxbox.
"""
import os
import subprocess
import time

DISPLAY = ":1"
HOME = os.path.expanduser("~")
FB = os.path.join(HOME, ".fluxbox")
env = os.environ.copy()
env["DISPLAY"] = DISPLAY


def run(cmd, timeout=8):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
        print("$", " ".join(cmd), "->", r.returncode, (r.stdout or "")[:300])
        return r
    except Exception as e:
        print("ERR", cmd, e)
        return None


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    print("wrote", path, len(text), "bytes")


def main():
    os.makedirs(FB, exist_ok=True)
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
session.screen0.showwindowposition: false
session.screen0.menuMode: False
session.modKey: Mod1
session.appsFile: ~/.fluxbox/apps
session.menuFile: ~/.fluxbox/menu
session.keyFile: ~/.fluxbox/keys
""")
    write(os.path.join(FB, "menu"), """[begin] (Fluxbox)
  [exec] (xterm) {xterm} <>
  [exec] (Run) {fbrun} <>
  [workspaces] (Workspaces)
  [reconfig] (Reconfigure)
  [restart] (Restart)
  [exit] (Exit)
[end]
""")
    write(os.path.join(FB, "apps"), "")
    write(os.path.join(FB, "keys"), """Mod1 Tab :NextWindow
Mod1 F1 :Workspace 1
Mod1 F2 :Workspace 2
Mod1 F3 :Workspace 3
Mod1 F4 :Workspace 4
""")
    # restart fluxbox to pick up toolbar
    run(["pkill", "fluxbox"])
    time.sleep(1)
    subprocess.Popen(["fluxbox", "-display", DISPLAY], env=env)
    time.sleep(2)
    run(["xsetroot", "-solid", "#2e6b9e"])
    subprocess.Popen(["xterm"], env=env)
    print("desktop v3 up: toolbar enabled bottom, normal windows, menu, xterm")
    while True:
        time.sleep(10)


if __name__ == "__main__":
    main()
