# The browser's order of events: the canvas resizes the screen FIRST, and the
# desktop starts afterwards.  The nested desktop is then created on a screen
# that is already smaller than the geometry it asks for.
#
# old.py is the same script without fit_to_screen(), so this shows what the
# browser does to a desktop that does not resize itself:
#   node tools/upload.js .work/xfce-prefix.py old.py
#
# Run it in a graphics container:
#   node tools/gshell.js --file tools/probe-canvas-order.sh --timeout 200000
set +e
echo "=== the screen as the browser's canvas leaves it (795x561) ==="
xrandr --fb 795x561 -d :1 2>&1 | head -2
xdpyinfo -display :1 | grep dimensions
echo "=== now start the desktop: the browser's order ==="
cd /root/JuiceMind/project || exit 1
ls
nohup python3 -u old.py > /tmp/old.log 2>&1 &
sleep 50
tail -5 /tmp/old.log
echo "=== sizes ==="
xdpyinfo -display :1 | grep dimensions
xdpyinfo -display :2 | grep dimensions
echo "=== the vncviewer window on :1 ==="
xwininfo -root -tree -display :1 | grep -i tiger
echo "=== the panel on :2 ==="
xwininfo -root -tree -display :2 | grep -i panel
echo "=== pixels (795x561 view of each) ==="
for f in 1 2; do
  ffmpeg -hide_banner -loglevel error -f x11grab -video_size 795x561 -i :$f -frames:v 1 -y /tmp/o$f.png
  echo ":$f centre $(ffmpeg -hide_banner -loglevel error -i /tmp/o$f.png -vf crop=1:1:397:280 -f rawvideo -pix_fmt rgb24 - | od -An -tu1)"
  echo ":$f strip  $(ffmpeg -hide_banner -loglevel error -i /tmp/o$f.png -vf crop=795:27:0:534,scale=1:1 -f rawvideo -pix_fmt rgb24 - | od -An -tu1)"
done
echo "=== done ==="
