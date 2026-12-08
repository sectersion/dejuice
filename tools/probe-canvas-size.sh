# Resize the platform's display the way the browser's canvas does, and watch
# what happens to the nested desktop.
#
# The browser's canvas IS the container's screen: noVNC asks the VNC server
# for a framebuffer of the canvas's size, and the server resizes :1 to match.
# This script does the same thing by hand (xrandr --fb), which is the only
# way to see the propagation without a browser.
#
# Run it in a graphics container:
#   node tools/gshell.js --file tools/probe-canvas-size.sh --timeout 200000
set +e
cd /root/JuiceMind/project || exit 1
nohup python3 -u main.py > /tmp/main.log 2>&1 &
sleep 35
echo "=== before the resize ==="
xdpyinfo -display :1 | grep dimensions
xdpyinfo -display :2 | grep dimensions
xwininfo -root -tree -display :1 | grep -i tiger
xwininfo -root -tree -display :2 | grep -i panel
echo "=== resize :1 to 795x561 -- what the browser's canvas does ==="
xrandr --fb 795x561 -d :1 2>&1 | head -3
sleep 6
echo "=== after the resize ==="
xdpyinfo -display :1 | grep dimensions
xdpyinfo -display :2 | grep dimensions
xwininfo -root -tree -display :1 | grep -i tiger
xwininfo -root -tree -display :2 | grep -i panel
echo "=== what each display shows now ==="
for f in 1 2; do
  ffmpeg -hide_banner -loglevel error -f x11grab -video_size 795x561 -i :$f \
    -frames:v 1 -y /tmp/s$f.png
  echo ":$f centre $(ffmpeg -hide_banner -loglevel error -i /tmp/s$f.png -vf crop=1:1:397:280 -f rawvideo -pix_fmt rgb24 - | od -An -tu1)"
  echo ":$f strip  $(ffmpeg -hide_banner -loglevel error -i /tmp/s$f.png -vf crop=795:27:0:534,scale=1:1 -f rawvideo -pix_fmt rgb24 - | od -An -tu1)"
done
echo "=== done ==="
