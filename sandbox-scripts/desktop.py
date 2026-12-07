"""JuiceMind graphics-container desktop bootstrap (v4).

Root cause of v3 failure:
- OSError EROFS writing /root/.fluxbox/init
- `rm /root/.fluxbox/init` -> "Device or resource busy" (bind-mounted image file, Dec 3)
- keys/menu/overlay/windowmenu ARE writable (0-byte, created today), init/apps are NOT
- Fix: never touch /root/.fluxbox/init. Use `fluxbox -rc /tmp/fb-init` with writable rc.

v4: write rc+menu+apps+keys to /tmp/fb/, pkill old kiosk fluxbox, start
`fluxbox -rc /tmp/fb/init -display :1` with toolbar appbar enabled.
"""
import os
import subprocess
import time

DISPLAY = ":1"
FB = "/tmp/fb"  # writable (tmpfs), avoids ro-bind /root/.fluxbox/init
env = os.environ.copy()
env["DISPLAY"] = DISPLAY


def run(cmd, timeout=8):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
        print("$", " ".join(cmd), "->", r.returncode, (r.stdout or "")[:300])
        if r.stderr:
            print("  stderr:", r.stderr[:300])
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
session.appsFile: /tmp/fb/apps
session.menuFile: /tmp/fb/menu
session.keyFile: /tmp/fb/keys
""")
    write(os.path.join(FB, "menu"), """[begin] (Fluxbox)
  [exec] (xterm) {xterm} <>
  [workspaces] (Workspaces)
  [reconfig] (Reconfigure)
  [restart] (Restart)
  [exit] (Exit)
[end]
""")
    write(os.path.join(FB, "apps"), "")
    write(os.path.join(FB, "keys"), """Mod1 Tab :NextWindow
""")
    run(["pkill", "fluxbox"])
    time.sleep(1)
    subprocess.Popen(["fluxbox", "-rc", os.path.join(FB, "init"), "-display", DISPLAY], env=env)
    time.sleep(2)
    run(["xsetroot", "-solid", "#2e6b9e"])
    subprocess.Popen(["xterm"], env=env)
    print("desktop v4 up: -rc /tmp/fb/init toolbar bottom, xterm")
    while True:
        time.sleep(10)


if __name__ == "__main__":
    main()
