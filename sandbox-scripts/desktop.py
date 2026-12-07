"""JuiceMind graphics-container desktop bootstrap (v1).

Target: code-runner-graphics container (DISPLAY=:1, Xtigervnc, fluxbox).
Goal: functioning linux desktop with appbar (taskbar) + apps.

v1: probe environment, ensure fluxbox + toolbar, launch xterm.
Run via graphics runner: language=python, enableGraphics=true.
"""
import os
import shutil
import subprocess
import time

DISPLAY = ":1"
env = os.environ.copy()
env["DISPLAY"] = DISPLAY


def sh(cmd, timeout=5):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
        return r.returncode, (r.stdout or "")[:2000], (r.stderr or "")[:500]
    except Exception as e:
        return -1, "", str(e)[:500]


def main():
    print("DISPLAY =", DISPLAY)
    print("probing desktop processes...")
    for probe in (["pgrep", "-a", "Xvnc"], ["pgrep", "-a", "fluxbox"],
                  ["pgrep", "-a", "tint2"], ["pgrep", "-a", "lxpanel"],
                  ["pgrep", "-a", "xfce4-panel"], ["which", "fluxbox"],
                  ["which", "tint2"], ["which", "lxpanel"],
                  ["which", "xfce4-panel"], ["which", "xterm"],
                  ["which", "pcmanfm"], ["which", "firefox"],
                  ["ls", "/opt/xstartup"]):
        code, out, err = sh(probe)
        print("$", " ".join(probe), "->", code, out.strip().split("\n")[0][:200] if out.strip() else err[:100])

    # ensure fluxbox (provides slit/toolbar appbar)
    code, out, _ = sh(["pgrep", "fluxbox"])
    if code != 0:
        print("starting fluxbox...")
        subprocess.Popen(["fluxbox"], env=env)
        time.sleep(2)
    else:
        print("fluxbox already running")

    # ensure taskbar/panel appbar (prefer tint2, fallback lxpanel/xfce4-panel)
    for panel in ("tint2", "lxpanel", "xfce4-panel"):
        if shutil.which(panel):
            code, _, _ = sh(["pgrep", panel])
            if code != 0:
                print(f"starting {panel}...")
                subprocess.Popen([panel], env=env)
                time.sleep(1)
            else:
                print(f"{panel} already running")
            break

    # terminal on the desktop
    print("launching xterm...")
    subprocess.Popen(["xterm"], env=env)

    print("desktop v1 up: fluxbox toolbar + panel + xterm")
    while True:
        time.sleep(10)


if __name__ == "__main__":
    main()
