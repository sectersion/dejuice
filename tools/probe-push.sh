# What is in the container, and is :1 there?
#
# Run it with:   node tools/gshell.js --file tools/probe-push.sh
#
# The clipboard push test needs three things: the project files (the deb
# tarball with xsel), a live :1 X server, and the VNC port 5901 to talk to.
cd /root/JuiceMind/project || exit 1

echo "=== the project directory ==="
ls -la

echo
echo "=== the displays ==="
for d in :1 :2; do
  echo "--- $d ---"
  DISPLAY=$d xdpyinfo 2>&1 | head -2
done

echo
echo "=== the processes ==="
for p in /proc/[0-9]*; do
  c=$(cat "$p/cmdline" 2>/dev/null | tr '\000' ' ')
  [ -n "$c" ] && echo "${p#/proc/}: $c"
done

echo
echo "=== the listening sockets ==="
cat /proc/net/tcp 2>/dev/null | head -20

echo
echo "=== is xsel there already? ==="
ls -l /opt/xfce/usr/bin/xsel 2>&1
