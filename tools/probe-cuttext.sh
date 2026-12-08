#!/bin/sh
# What does the platform's own VNC server look like, and does it send cut text?
#
# The browser's canvas is an RFB client of the container's :1 -- the X server
# the platform starts (tigervncserver -> Xtigervnc :1 -> websockify).  If that
# server does not forward the CLIPBOARD selection as a ServerCutText message,
# then nothing the container owns on :1 will ever reach the browser.
#
# So: what is the platform's Xvnc actually running with, and what config does
# it read?

echo "=== every process in the container ==="
for p in /proc/[0-9]*; do
  c=$(cat "$p/cmdline" 2>/dev/null | tr '\000' ' ')
  [ -n "$c" ] && echo "${p#/proc/}: $c"
done

echo
echo "=== listening sockets (local address hex, state) ==="
cat /proc/net/tcp 2>/dev/null

echo
echo "=== tigervnc config files ==="
ls -la /root/.vnc /etc/tigervnc 2>&1
echo "--- /etc/tigervnc/vncserver-config-defaults ---"
cat /etc/tigervnc/vncserver-config-defaults 2>&1
echo "--- /root/.vnc/config ---"
cat /root/.vnc/config 2>&1

echo
echo "=== which vnc binaries exist? ==="
ls -l /usr/bin/*vnc* /usr/bin/Xvnc /usr/bin/Xtigervnc /usr/bin/tigervncserver 2>&1
