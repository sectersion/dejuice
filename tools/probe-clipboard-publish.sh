# Does the script publish the clipboard to the platform display?
#
# Run it with:   node tools/gshell.js --file tools/probe-clipboard-publish.sh
#
# The container is per connection, so this script starts the desktop itself
# and tests the clipboard in the same run.
cd /root/JuiceMind/project || exit 1

nohup python3 -u main.py > /tmp/xfce.log 2>&1 &

for i in $(seq 1 40); do
  DISPLAY=:2 xdpyinfo >/dev/null 2>&1 && break
  sleep 1
done
sleep 6

XSEL=/opt/xfce/usr/bin/xsel

echo "=== the script's log ==="
cat /tmp/xfce.log

echo "=== who owns :1's CLIPBOARD? ==="
DISPLAY=:1 xprop -root CLIPBOARD 2>&1

echo "=== what does :1 say? ==="
echo ":1 says: [$(DISPLAY=:1 "$XSEL" -b -o 2>&1)]"

echo "=== and the nested desktop, via TigerVNC's cut text? ==="
echo ":2 says: [$(DISPLAY=:2 "$XSEL" -b -o 2>&1)]"

echo "=== is xsel still running (the selection held)? ==="
for p in /proc/[0-9]*; do
  [ -r "$p/cmdline" ] || continue
  case "$(tr '\0' ' ' < "$p/cmdline" 2>/dev/null)" in
    *xsel*) echo "xsel pid=${p#/proc/}: $(tr '\0' ' ' < "$p/cmdline")";;
  esac
done

echo "=== done ==="
