# Probe the nested XFCE desktop from inside the container.
#
# Run it with:   node tools/gshell.js --file tools/probe-nested-desktop.sh
#
# The container is per connection: /opt/xfce, the display :2 and the config
# directory are gone the moment the connection closes.  So this script starts
# the desktop itself and tests it in the same run -- a second connection finds
# no /opt/xfce and no display at all.
#
# It expects the project's main.py to be sandbox-scripts/xfce.py (see
# tools/upload.js).
cd /root/JuiceMind/project || exit 1

nohup python3 -u main.py > /tmp/xfce.log 2>&1 &

# Wait for the desktop instead of sleeping a fixed amount: the root window is
# only painted once the compositor is off, so the root pixel is the signal that
# the WM is up and the screen is not a black void.
root_pixel() {
  ffmpeg -hide_banner -loglevel error -f x11grab -video_size 1280x728 \
    -i :2 -frames:v 1 -vf "crop=1:1:640:300" -f rawvideo -pix_fmt rgb24 - 2>/dev/null \
    | od -An -tu1 | tr -s ' '
}
for i in $(seq 1 40); do
  case "$(root_pixel)" in
    *43*54*72*) echo "root pixel: $(root_pixel)  (43 54 72 = #2b3648, not black)"; break;;
  esac
  sleep 1
done

# Borrow the window manager's environment: it holds the LD_LIBRARY_PATH the
# unpacked XFCE needs, the session bus address the script started, and the
# XDG_* settings the panel was given.  Without them xfconf-query cannot even
# load libxfconf, and the bus query hits the platform's bus instead of ours.
WMPID=""
for p in /proc/[0-9]*; do
  [ -r "$p/cmdline" ] || continue
  case "$(tr '\0' ' ' < "$p/cmdline" 2>/dev/null)" in
    *bin/xfwm4*) WMPID=${p#/proc/};;
  esac
done
echo "wm pid=$WMPID"
if [ -n "$WMPID" ]; then
  tr '\0' '\n' < "/proc/$WMPID/environ" 2>/dev/null \
    | grep -E '^[A-Za-z_][A-Za-z0-9_]*=' > /tmp/wmenv.txt
  while IFS= read -r line; do export "$line"; done < /tmp/wmenv.txt
fi
export DISPLAY=:2
echo "cfg=$XDG_CONFIG_HOME"

echo "=== the script's own log ==="
cat /tmp/xfce.log

echo "=== who owns the xfconf bus name? ==="
dbus-send --session --dest=org.freedesktop.DBus --print-reply \
  --type=method_call / org.freedesktop.DBus.ListNames 2>/dev/null \
  | grep -o '"org.xfce.Xfconf"' || echo "NO Xfconf name -- the WM is on its built-in defaults"

echo "=== what the WM thinks its settings are ==="
/opt/xfce/usr/bin/xfconf-query -c xfwm4 -p /general/theme 2>&1
/opt/xfce/usr/bin/xfconf-query -c xfwm4 -p /general/use_compositing 2>&1

echo "=== the window list ==="
wmctrl -l 2>&1 || echo "no wmctrl"

echo "=== launch a terminal from the desktop ==="
xterm -bg "#0d1117" -fg "#c9d1d9" -fa Monospace -fs 11 &
sleep 4
wmctrl -l 2>&1

echo "=== the file manager: is everything it links against there? ==="
ls -l /root/JuiceMind/project/xfce-debs.tar.gz 2>&1
ls /opt/xfce/usr/share/applications/ 2>&1
ldd /opt/xfce/usr/bin/thunar 2>&1 | grep -i "not found" || echo "all libraries found"

echo "=== launch the file manager from the desktop ==="
/opt/xfce/usr/bin/thunar 2>/tmp/thunar.log &
sleep 8
echo "--- thunar's log ---"
cat /tmp/thunar.log
wmctrl -l 2>&1

echo "=== the clipboard: can the container own the X selection? ==="
ls -l /opt/xfce/usr/bin/xsel 2>&1
for d in :1 :2; do
  DISPLAY=$d /opt/xfce/usr/bin/xsel -b -i "CLIPME-$d" 2>&1
  echo "$d says: [$(DISPLAY=$d /opt/xfce/usr/bin/xsel -b -o 2>&1)]"
done

echo "=== screenshot of :2 (base64 follows) ==="
ffmpeg -hide_banner -loglevel error -f x11grab -video_size 1280x728 \
  -i :2 -frames:v 1 -y /tmp/shot.png 2>&1
base64 -w0 /tmp/shot.png
echo ""
echo "=== done ==="
