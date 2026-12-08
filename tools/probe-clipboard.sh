# Does the container own the X CLIPBOARD selection?
#
# Run it with:   node tools/gshell.js --file tools/probe-clipboard.sh
#
# The clipboard is the only text channel the browser's VNC client reads out
# of the X server: Xvnc sends the CLIPBOARD selection to its RFB clients as
# a ServerCutText message, and the platform's noVNC client turns that into a
# CustomEvent("clipboard").  So "can the container own the selection" is the
# question -- not "can it read a file".
cd /root/JuiceMind/project || exit 1

echo "=== unpack the debs (idempotent) ==="
python3 -u main.py > /tmp/xfce.log 2>&1 &
sleep 20
ls -l /opt/xfce/usr/bin/xsel 2>&1
ldd /opt/xfce/usr/bin/xsel 2>&1 | grep -i "not found" || echo "all libraries found"

echo "=== which displays are there? ==="
for d in :1 :2; do
  echo "--- $d ---"
  DISPLAY=$d xdpyinfo 2>&1 | head -2
done

echo "=== own the selection and read it back ==="
for d in :1 :2; do
  printf 'CLIPME-%s' "$d" | DISPLAY=$d /opt/xfce/usr/bin/xsel -b -i 2>&1
  echo "$d says: [$(DISPLAY=$d /opt/xfce/usr/bin/xsel -b -o 2>&1)]"
done

echo "=== is the selection owned by xsel? ==="
DISPLAY=:1 xprop -root 2>&1 | grep -i clipboard || echo "no CLIPBOARD property on the root"

echo "=== done ==="
