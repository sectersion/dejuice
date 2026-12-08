# Does the clipboard cross from the nested desktop to the platform display?
#
# Run it with:   node tools/gshell.js --file tools/probe-clipboard-bridge.sh
#
# The container is per connection, so this script starts the desktop itself.
#
# The chain we are testing:
#
#   xsel on :2  ->  Xtigervnc :2 (cut text)  ->  vncviewer  ->  Xtigervnc :1
#                ->  the platform's RFB client in the browser
#
# TigerVNC's vncviewer is an X client on :1 and an RFB client of :2, so if it
# forwards cut text, the middle of that chain already exists and we do not
# have to write a bridge.
cd /root/JuiceMind/project || exit 1

nohup python3 -u main.py > /tmp/xfce.log 2>&1 &

# Wait for the nested server, then for the vncviewer to attach.
for i in $(seq 1 40); do
  DISPLAY=:2 xdpyinfo >/dev/null 2>&1 && break
  sleep 1
done
sleep 5

XSEL=/opt/xfce/usr/bin/xsel

echo "=== what is in the tarball ==="
ls -l /root/JuiceMind/project/xfce-debs.tar.gz
ls -l "$XSEL" 2>&1

echo "=== the vncviewer: which display does it talk to? ==="
for p in /proc/[0-9]*; do
  [ -r "$p/cmdline" ] || continue
  case "$(tr '\0' ' ' < "$p/cmdline" 2>/dev/null)" in
    *vncviewer*) echo "vncviewer pid=${p#/proc/}: $(tr '\0' ' ' < "$p/cmdline")";;
  esac
done
echo "--- vncviewer's config ---"
cat /root/.vnc/config 2>&1 || echo "no /root/.vnc/config"

echo "=== the CLIPBOARD properties ==="
DISPLAY=:1 xprop -root CLIPBOARD 2>&1
DISPLAY=:2 xprop -root CLIPBOARD 2>&1

echo "=== :2 -> :1  (nested desktop to platform display) ==="
printf 'FROM-NESTED-42' | DISPLAY=:2 "$XSEL" -b -i
sleep 2
echo ":1 says: [$(DISPLAY=:1 "$XSEL" -b -o 2>&1)]"

echo "=== :1 -> :2  (platform display to nested desktop) ==="
printf 'FROM-PLATFORM-42' | DISPLAY=:1 "$XSEL" -b -i
sleep 2
echo ":2 says: [$(DISPLAY=:2 "$XSEL" -b -o 2>&1)]"

echo "=== done ==="
