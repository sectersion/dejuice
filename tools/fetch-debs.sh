#!/bin/sh
# Fetch the Ubuntu debs the nested XFCE desktop needs and pack them into one
# tarball.
#
# The image has no XFCE, no package manager and no network to fetch it with,
# so the debs are downloaded here (Ubuntu 22.04 "jammy", amd64) and shipped
# to the container as a single tarball.  sandbox-scripts/xfce.py unpacks it
# with dpkg-deb -x into /opt/xfce -- nothing is installed, dpkg is not
# involved.
#
# Usage:  sh tools/fetch-debs.sh
# Output: .work/xfce-debs.tar.gz   (upload it with tools/upload.js)
#
# The list is the set of libraries the shipped binaries actually link
# against, plus the file manager and the clipboard tool.  Everything else --
# GTK3, cairo, pango, libICE, libSM, the mime database -- the image already
# has.
#
# xsel is the odd one out: it is a program, not a library, and it is the only
# way to hand text to the X CLIPBOARD selection, which is how a container
# talks to the browser's VNC client.
set -e

BASE=${BASE:-http://archive.ubuntu.com/ubuntu}
DEBS=.work/debs
STAGE=.work/stage
OUT=.work/xfce-debs.tar.gz

# shellcheck disable=SC2016
cat <<'LIST' > /tmp/jm-debs.txt
pool/universe/e/exo/exo-utils_4.16.3-1_amd64.deb
pool/main/libd/libdbusmenu/libdbusmenu-glib4_16.04.1+18.10.20180917-0ubuntu8_amd64.deb
pool/main/libd/libdbusmenu/libdbusmenu-gtk3-4_16.04.1+18.10.20180917-0ubuntu8_amd64.deb
pool/main/libd/libdbusmenu/libdbusmenu-jsonloader4_16.04.1+18.10.20180917-0ubuntu8_amd64.deb
pool/universe/e/exo/libexo-2-0_4.16.3-1_amd64.deb
pool/universe/e/exo/libexo-common_4.16.3-1_all.deb
pool/universe/g/garcon/libgarcon-1-0_4.16.1-1_amd64.deb
pool/universe/g/garcon/libgarcon-common_4.16.1-1_all.deb
pool/universe/g/garcon/libgarcon-gtk3-1-0_4.16.1-1_amd64.deb
pool/main/libn/libnotify/libnotify4_0.7.9-3ubuntu5_amd64.deb
pool/main/s/startup-notification/libstartup-notification0_0.12-6build2_amd64.deb
pool/universe/t/thunar/libthunarx-3-0_4.16.10-1_amd64.deb
pool/main/libw/libwnck3/libwnck-3-0_40.1-1_amd64.deb
pool/main/libw/libwnck3/libwnck-3-common_40.1-1_all.deb
pool/main/x/xcb-util/libxcb-util1_0.4.0-1build2_amd64.deb
pool/universe/x/xfce4-panel/libxfce4panel-2.0-4_4.16.3-1_amd64.deb
pool/universe/libx/libxfce4ui/libxfce4ui-2-0_4.16.1-1_amd64.deb
pool/universe/libx/libxfce4ui/libxfce4ui-common_4.16.1-1_all.deb
pool/universe/libx/libxfce4util/libxfce4util-common_4.16.0-1_all.deb
pool/universe/libx/libxfce4util/libxfce4util7_4.16.0-1_amd64.deb
pool/universe/x/xfconf/libxfconf-0-3_4.16.0-2_amd64.deb
pool/main/libx/libxfixes/libxfixes3_6.0.0-1_amd64.deb
pool/universe/libx/libxpresent/libxpresent1_1.0.0-2build1_amd64.deb
pool/main/libx/libxres/libxres1_1.2.1-1_amd64.deb
pool/universe/t/thunar/thunar-data_4.16.10-1_all.deb
pool/universe/t/thunar/thunar_4.16.10-1_amd64.deb
pool/universe/x/xfce4-panel/xfce4-panel_4.16.3-1_amd64.deb
pool/universe/x/xfconf/xfconf_4.16.0-2_amd64.deb
pool/universe/x/xfwm4/xfwm4_4.16.1-1_amd64.deb
pool/universe/x/xsel/xsel_1.2.0+git9bfc13d.20180109-3_amd64.deb
LIST

mkdir -p "$DEBS" "$STAGE"
while read -r path; do
  [ -n "$path" ] || continue
  name=$(basename "$path")
  if [ ! -s "$DEBS/$name" ]; then
    echo "fetching $name"
    curl -sSfL "$BASE/$path" -o "$DEBS/$name"
  fi
  cp "$DEBS/$name" "$STAGE/$name"
done < /tmp/jm-debs.txt

tar -czf "$OUT" -C "$STAGE" .
ls -l "$OUT"
