# Run the clipboard push script in the container and show what it says.
#
# Run it with:   node tools/gshell.js --file tools/probe-pushrun.sh
cd /root/JuiceMind/project || exit 1

python3 -u push.py 5 2>&1

echo
echo "=== and the X server's own view of the selection ==="
DISPLAY=:1 xprop -root 2>&1 | grep -i -E "clipboard|selection" || echo "(nothing on the root window)"
