import os
import subprocess
import time

env = os.environ.copy()
env["DISPLAY"] = ":1"

# 1. Start the virtual X server on :1
subprocess.Popen(["Xvfb", ":1", "-screen", "0", "1280x800x24"])
time.sleep(1)

# 2. Start the VNC server so you can view :1 in the browser
subprocess.Popen(["x11vnc", "-display", ":1", "-nopw", "-forever", "-shared"])
time.sleep(1)

# 3. Start Fluxbox and xterm
subprocess.Popen(["/usr/bin/fluxbox"], env=env)
time.sleep(1)
subprocess.Popen(["/usr/bin/xterm"], env=env)

# Keep container alive
while True:
    time.sleep(10)
