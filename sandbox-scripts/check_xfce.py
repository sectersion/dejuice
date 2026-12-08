"""Static check for xfce.py -- stdlib only, no container needed.

The risky part of shipping XFCE is the ELF patch: xfwm4 has its config
directory baked in as a NUL-terminated string, and we overwrite it in place
with a shorter path.  If the replacement is longer than the original we
corrupt the bytes after it; if it is not NUL-terminated the binary reads
past it; if the path occurs twice and we only fix one, the WM still looks
in the read-only /usr.  xfce4-panel has the same problem with eight paths
(its plugin directories, the migrate binary, the wrapper).  Check all of
that, on synthetic files and on the real binaries when the tarball is
around.

  1. NEW_PATH fits inside OLD_PATH and is NUL-terminated.
  2. Patching a synthetic file replaces every copy and changes no length.
  3. The same patch on the real xfwm4 leaves an intact ELF with the new path.
  4. No int literal may reach subprocess args -- Popen needs str.
  5. spawn_env really spawns -- it used to hand Popen the env keyword twice
     and die with TypeError, which is only visible when the code runs.
  6. Every panel replacement fits in the literal it replaces.
  7. Patching a synthetic file with all eight literals replaces them all.
  8. The same patch on the real xfce4-panel leaves an intact ELF.
  9. The panel profile and the menu spec are well-formed XML.
 10. The menu spec lands where garcon will look for it.  garcon composes
     menus/<XDG_MENU_PREFIX>applications.menu and searches the *config*
     dirs only; the .desktop files have to be in $XDG_DATA_DIRS/applications,
     and the spec needs <DefaultAppDirs/> or garcon scans no app dir at all.
 11. The themes path fits, and the deb supplies the Default theme.
 12. A literal that is a prefix of a longer string is never patched.
 13. xfwm4's settings channel is well-formed, names a theme the deb ships,
     turns the compositor off (with it on, xfwm4 repaints the root window
     and the desktop background is lost), and builds property paths that
     xfconfd can parse -- a path with "//" in it segfaults the daemon and
     every client falls back to its defaults, silently.
 14. The file manager's menu entry is valid and names the copy under
     /opt/xfce -- the deb's own "Exec=thunar %F" only works because the
     panel's PATH happens to have our prefix in it.
 15. Its D-Bus service file names our copy too: the deb's says
     "/usr/bin/Thunar", and /usr is read-only and has no Thunar in it.
 16. The tarball ships the file manager, its data and the two libraries it
     needs that the image does not have (libnotify4, libthunarx-3-0), and
     the deb really does ship the binary and the icon we refer to.
 17. The tarball ships xsel -- the only way to hand text to the X CLIPBOARD
     selection, which is how a container talks to the browser -- and the
     binary needs nothing the image does not already have.

Run: python sandbox-scripts/check_xfce.py
"""
import ast
import importlib.util
import io
import os
import pathlib
import re
import subprocess
import sys
import tarfile
import tempfile
import xml.etree.ElementTree as ET

HERE = pathlib.Path(__file__).parent
spec = importlib.util.spec_from_file_location("xfce", HERE / "xfce.py")
xfce = importlib.util.module_from_spec(spec)
spec.loader.exec_module(xfce)

errors = []

# check 10 rewrites the module's paths to run against a temp dir; keep the
# originals so the checks after it see the real thing.
ORIG_PREFIX = xfce.PREFIX
ORIG_CONFIG_HOME = xfce.CONFIG_HOME
ORIG_ENV = xfce.ENV


def deb_member(data, name):
    """Pull one file out of a .deb: an ar archive holding a tarball."""
    if not data.startswith(b"!<arch>\n"):
        raise ValueError("not an ar archive")
    off = 8
    while off + 60 <= len(data):
        hdr = data[off:off + 60]
        member = hdr[0:16].decode("ascii", "replace").strip()
        size = int(hdr[48:58].decode("ascii", "replace").strip())
        body = data[off + 60:off + 60 + size]
        if member.startswith("data.tar"):
            with tarfile.open(fileobj=io.BytesIO(body), mode="r:*") as tf:
                return tf.extractfile(name).read()
        off += 60 + size + (size % 2)
    raise KeyError(name)


def deb_names(data):
    """Every file name inside a .deb's data tarball."""
    if not data.startswith(b"!<arch>\n"):
        raise ValueError("not an ar archive")
    off = 8
    while off + 60 <= len(data):
        hdr = data[off:off + 60]
        size = int(hdr[48:58].decode("ascii", "replace").strip())
        body = data[off + 60:off + 60 + size]
        if hdr[0:16].decode("ascii", "replace").strip().startswith("data.tar"):
            with tarfile.open(fileobj=io.BytesIO(body), mode="r:*") as tf:
                return tf.getnames()
        off += 60 + size + (size % 2)
    raise KeyError("data.tar")


def deb_member_zst(deb_bytes, name):
    """Same, for the zstd payloads python's tarfile cannot read.

    node has had zstd in zlib since v22; the repo already needs node for the
    API tooling, so use the extractor we already have.
    """
    script = HERE.parent / ".work" / "debextract.js"
    if not script.exists():
        raise FileNotFoundError("no .work/debextract.js")
    out = pathlib.Path(tempfile.mkdtemp())
    with tempfile.NamedTemporaryFile(suffix=".deb", delete=False) as fh:
        fh.write(deb_bytes)
        deb_path = fh.name
    subprocess.run(["node", str(script), deb_path, str(out), name],
                   check=True, capture_output=True)
    return (out / name).read_bytes()


def tarball_deb(name_fragment):
    """The .deb whose name contains the fragment, from the local tarball."""
    tarball = HERE.parent / ".work" / "xfce-debs.tar.gz"
    if not tarball.exists():
        return None
    with tarfile.open(tarball) as tf:
        debname = next((m.name for m in tf.getmembers()
                        if m.name.endswith(".deb")
                        and name_fragment in m.name), None)
        if debname is None:
            return None
        return tf.extractfile(debname).read()


# 1. the replacement must fit and terminate
if len(xfce.NEW_PATH) > len(xfce.OLD_PATH):
    errors.append("NEW_PATH (%d bytes) is longer than OLD_PATH (%d) -- the "
                  "patch would corrupt the bytes after it"
                  % (len(xfce.NEW_PATH), len(xfce.OLD_PATH)))
if not xfce.NEW_PATH.endswith(b"\x00"):
    errors.append("NEW_PATH is not NUL-terminated -- the binary would read past it")
if xfce.NEW_PATH[:-1].find(b"\x00") >= 0:
    errors.append("NEW_PATH has an embedded NUL")
if b"/" not in xfce.NEW_PATH:
    errors.append("NEW_PATH has no directory component")

# 2. the patch on a synthetic file with two copies of the path
#
#     The copies have to stand alone (NUL on both sides), because a literal
#     that is a prefix of a longer string shares its storage with it.
with tempfile.TemporaryDirectory() as tmp:
    fake = pathlib.Path(tmp) / "fake"
    stub = pathlib.Path(tmp) / "stub"
    stub.write_bytes(b"stub")
    original = b"\x00" + xfce.OLD_PATH + b"\x00" + xfce.OLD_PATH + b"\x00"
    fake.write_bytes(original)
    n = xfce.patch_defaults_path(binary=str(fake), src=str(stub),
                                  defaults_dir=str(pathlib.Path(tmp) / "d"))
    blob = fake.read_bytes()
    if n != 2:
        errors.append("patch reported %d replacements, expected 2" % n)
    if xfce.OLD_PATH in blob:
        errors.append("patch left the old path in the file")
    if blob.count(xfce.NEW_PATH[:-1]) != 2:
        errors.append("patch did not write both new paths")
    if len(blob) != len(original):
        errors.append("patch changed the file length")
    if not (pathlib.Path(tmp) / "d" / "defaults").exists():
        errors.append("patch did not copy the defaults file")

# 3. the same patch on the real binary, when we have the tarball
try:
    deb = tarball_deb("xfwm4")
    if deb is None:
        print("note: no xfwm4 deb in the tarball -- skipped the real-binary check")
    else:
        real = deb_member(deb, "./usr/bin/xfwm4")
except Exception as e:                        # noqa: BLE001 - report, do not crash
    errors.append("could not pull xfwm4 out of the tarball: %s" % e)
    real = None
if real is not None:
    with tempfile.TemporaryDirectory() as tmp:
        binary = pathlib.Path(tmp) / "xfwm4"
        binary.write_bytes(real)
        stub = pathlib.Path(tmp) / "defaults"
        stub.write_bytes(b"stub")
        n = xfce.patch_defaults_path(binary=str(binary), src=str(stub),
                                      defaults_dir=str(pathlib.Path(tmp)))
        blob = binary.read_bytes()
        if blob[:4] != b"\x7fELF":
            errors.append("patched binary is not an ELF any more")
        if xfce.OLD_PATH in blob:
            errors.append("real binary still contains the old path")
        if xfce.NEW_PATH[:-1] not in blob:
            errors.append("real binary does not contain the new path")
        if xfce.THEME_OLD in blob:
            errors.append("real binary still contains the themes path")
        if xfce.THEME_NEW[:-1] not in blob:
            errors.append("real binary does not contain the new themes path")
        if n < 2:
            errors.append("real binary had no copy of the path to patch")
        print("real xfwm4: patched %d occurrence(s), %d bytes" % (n, len(blob)))

# 4. no int literals in subprocess arguments
tree = ast.parse((HERE / "xfce.py").read_text(encoding="utf-8"))
for node in ast.walk(tree):
    if not isinstance(node, ast.Call):
        continue
    fname = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
    if fname not in ("spawn", "spawn_env", "Popen", "run", "call"):
        continue
    args = list(node.args) + [kw.value for kw in node.keywords]
    for a in args:
        if isinstance(a, ast.Constant) and isinstance(a.value, int) and not isinstance(a.value, bool):
            errors.append("line %d: int literal %r passed to %s() -- Popen needs str" % (
                node.lineno, a.value, fname))

# 5. spawn_env must actually spawn: it used to pass env= to Popen *and*
#    accept an env= keyword, so the panel died with "got multiple values for
#    keyword argument 'env'".  Only running it catches that.
try:
    proc = xfce.spawn_env(sys.executable, "-c", "import os; os.exit(0)")
    proc.wait(timeout=20)
    proc = xfce.spawn_env(sys.executable, "-c", "import os; os.exit(0)",
                          env=dict(xfce.ENV, JM_CHECK="1"))
    proc.wait(timeout=20)
except Exception as e:                                # noqa: BLE001 - report it
    errors.append("spawn_env raised %s: %s" % (type(e).__name__, e))

# 6. every panel replacement has to fit in the literal it replaces
seen = set()
for old, new in xfce.PANEL_PATHS:
    if len(new) > len(old):
        errors.append("panel replacement %r does not fit in %r" % (new, old))
    if old in seen:
        errors.append("panel path %r listed twice" % old)
    seen.add(old)

# 7. patch_panel_paths on a synthetic file holding all eight literals
with tempfile.TemporaryDirectory() as tmp:
    fake = pathlib.Path(tmp) / "panel"
    blob = bytearray(b"\x7fELF" + b"\x00" * 16)
    for old, _new in xfce.PANEL_PATHS:
        blob += old + b"\x00"
    original = len(blob)
    fake.write_bytes(bytes(blob))
    n = xfce.patch_panel_paths(binary=str(fake))
    out = fake.read_bytes()
    if n != len(xfce.PANEL_PATHS):
        errors.append("panel patch reported %d replacements, expected %d"
                      % (n, len(xfce.PANEL_PATHS)))
    if len(out) != original:
        errors.append("panel patch changed the file length")
    if out[:4] != b"\x7fELF":
        errors.append("panel patch did not leave an ELF header")
    for old, new in xfce.PANEL_PATHS:
        if old in out:
            errors.append("panel patch left %r behind" % old)
        if new.rstrip(b"\x00") not in out:
            errors.append("panel patch did not write %r" % new)

# 8. the same patch on the real xfce4-panel
try:
    deb = tarball_deb("xfce4-panel")
    if deb is None:
        print("note: no xfce4-panel deb in the tarball -- skipped the real check")
    else:
        try:
            real = deb_member(deb, "./usr/bin/xfce4-panel")
        except Exception:                   # noqa: BLE001 - zstd payload
            real = deb_member_zst(deb, "usr/bin/xfce4-panel")
except Exception as e:                        # noqa: BLE001 - report, do not crash
    errors.append("could not pull xfce4-panel out of the tarball: %s" % e)
    real = None
if real is not None:
    with tempfile.TemporaryDirectory() as tmp:
        binary = pathlib.Path(tmp) / "xfce4-panel"
        binary.write_bytes(real)
        n = xfce.patch_panel_paths(binary=str(binary))
        blob = binary.read_bytes()
        if blob[:4] != b"\x7fELF":
            errors.append("patched panel is not an ELF any more")
        if len(blob) != len(real):
            errors.append("panel patch changed the binary length")
        for old, new in xfce.PANEL_PATHS:
            if old in blob:
                errors.append("real panel still contains %r" % old)
            if new.rstrip(b"\x00") not in blob:
                errors.append("real panel does not contain %r" % new)
        if n < len(xfce.PANEL_PATHS):
            errors.append("real panel: only %d of %d paths patched"
                          % (n, len(xfce.PANEL_PATHS)))
        print("real xfce4-panel: patched %d occurrence(s), %d bytes"
              % (n, len(blob)))

# 9. the profile and the menu spec have to be well-formed
try:
    root = ET.fromstring(xfce.PANEL_PROFILE)
    if root.tag != "channel" or root.get("name") != "xfce4-panel":
        errors.append("panel profile is not an xfce4-panel channel")
    names = [p.get("value") for p in root.iter("property")
             if p.get("name", "").startswith("plugin-")
             and p.get("type") == "string"]
    if not names:
        errors.append("panel profile names no plugins")
    if "applicationsmenu" not in names:
        errors.append("panel profile has no Applications Menu")
    vers = [p.get("value") for p in root.iter("property")
            if p.get("name") == "configver"]
    if vers != ["2"]:
        errors.append("panel profile configver is %r, expected 2 -- the panel "
                      "would spawn the migrate binary" % vers)
except ET.ParseError as e:
    errors.append("panel profile is not valid XML: %s" % e)
try:
    menu = ET.fromstring(xfce.MENU_XML)
    if not [m for m in menu.iter("Menu")]:
        errors.append("menu spec has no Menu element")
    if not [c for c in menu.iter("Category")]:
        errors.append("menu spec includes no category, so it would be empty")
except ET.ParseError as e:
    errors.append("menu spec is not valid XML: %s" % e)

# 10. the menu spec has to be where garcon looks for it
#
#     garcon builds the path as "menus/" + prefix + "applications.menu" and
#     searches g_get_user_config_dir() then g_get_system_config_dirs() --
#     the *data* dirs are never searched for a .menu file.  The .desktop
#     files are a different story: they are found in
#     g_get_system_data_dirs() + "/applications", and only if the spec says
#     <DefaultAppDirs/>.
if not xfce.ENV.get("XDG_MENU_PREFIX"):
    errors.append("XDG_MENU_PREFIX is empty -- garcon would look for "
                  "menus/applications.menu")
if xfce.MENU_NAME != xfce.ENV.get("XDG_MENU_PREFIX", "") + "applications.menu":
    errors.append("MENU_NAME %r is not <prefix>applications.menu" % xfce.MENU_NAME)
if not [d for d in ET.fromstring(xfce.MENU_XML).iter("DefaultAppDirs")]:
    errors.append("menu spec has no <DefaultAppDirs/> -- garcon would scan no "
                  "application directory and the menu would be empty")

with tempfile.TemporaryDirectory() as tmp:
    # relative paths: the XDG values are colon-separated, and a Windows path
    # carries a drive letter of its own.
    here = os.getcwd()
    os.chdir(tmp)
    try:
        xfce.CONFIG_HOME = "config"
        xfce.PREFIX = "prefix"
        xfce.ENV = dict(xfce.ENV,
                        XDG_CONFIG_HOME="config",
                        XDG_CONFIG_DIRS="prefix/etc/xdg",
                        XDG_DATA_DIRS="prefix/usr/share")
        xfce.write_menu()

        wanted = "menus/" + xfce.ENV["XDG_MENU_PREFIX"] + "applications.menu"
        cfg_dirs = ([xfce.ENV["XDG_CONFIG_HOME"]]
                    + xfce.ENV["XDG_CONFIG_DIRS"].split(":"))
        for cfg in cfg_dirs:
            if not cfg:
                continue
            if not (pathlib.Path(cfg) / wanted).exists():
                errors.append("no menu spec at %s -- garcon looks for %r there"
                              % (cfg, wanted))
        for data in xfce.ENV["XDG_DATA_DIRS"].split(":"):
            stray = pathlib.Path(data) / "menus" / xfce.MENU_NAME
            if stray.exists():
                errors.append("menu spec written to %s -- garcon never searches "
                              "the data dirs for a .menu file" % stray)
        app_dir = pathlib.Path(xfce.ENV["XDG_DATA_DIRS"].split(":")[0]) / "applications"
        for name in xfce.APPS:
            if not (app_dir / name).exists():
                errors.append("no %s in %s -- <DefaultAppDirs/> would not find it"
                              % (name, app_dir))
    finally:
        os.chdir(here)
        xfce.PREFIX = ORIG_PREFIX
        xfce.CONFIG_HOME = ORIG_CONFIG_HOME
        xfce.ENV = ORIG_ENV

# 11. the themes path, and the theme it has to find
#
#     xfwm4 looks for its decorations in <themes>/<name>/xfwm4/.  The image's
#     /usr/share/themes holds only a GTK theme (Default/gtk-3.0), so without
#     the patch the WM falls back to the decoration built into the binary.
#     Our deb has to supply the Default theme, or the patched path buys
#     nothing.
if len(xfce.THEME_NEW) > len(xfce.THEME_OLD):
    errors.append("the themes replacement does not fit in the literal")
if not xfce.THEME_NEW.endswith(b"\x00"):
    errors.append("the themes replacement is not NUL-terminated")
if not xfce.THEME_LINK.startswith(xfce.PREFIX):
    errors.append("the themes link points outside our prefix")
try:
    deb = tarball_deb("xfwm4")
    if deb is None:
        print("note: no xfwm4 deb in the tarball -- skipped the theme check")
    else:
        theme = deb_member(deb, "./usr/share/themes/Default/xfwm4/themerc")
        if not theme:
            errors.append("the deb's Default theme has an empty themerc")
        # the theme we ask for has to be one the deb actually ships, or
        # xfwm4 silently falls back to the decoration built into the binary
        names = deb_names(deb)
        if "./usr/share/themes/%s/xfwm4/themerc" % xfce.THEME not in names:
            errors.append("the deb ships no %s theme -- xfwm4 would fall back"
                          % xfce.THEME)
except Exception as e:                        # noqa: BLE001 - report, do not crash
    errors.append("could not read the Default theme out of the deb: %s" % e)

# 12. a literal that is only a prefix of a longer string must be left alone
with tempfile.TemporaryDirectory() as tmp:
    fake = pathlib.Path(tmp) / "merged"
    original = b"\x00" + xfce.OLD_PATH + b"-extra\x00"
    fake.write_bytes(original)
    n = xfce.patch_paths(str(fake), [(xfce.OLD_PATH, xfce.NEW_PATH)])
    if n:
        errors.append("patched %d merged occurrence(s) -- it shares storage "
                      "with a longer string" % n)
    if fake.read_bytes() != original:
        errors.append("patch changed a merged string")

# 13. xfwm4's settings channel
#
#     The theme and the compositor flag both have to be in the channel
#     before xfwm4 starts, and the theme has to be one the deb ships.
#     The compositor has to be off: with it on, xfwm4 owns the root window
#     and repaints it, so the desktop background is a black void.
#
#     And every channel file we write has to have paths xfconfd can parse.
#     The daemon builds a child's path as parent + "/" + name and checks it
#     with PROP_NAME_IS_VALID(name): it must start with "/", must be longer
#     than one character, and must not contain "//".  A name that already
#     starts with "/" makes the path "//general/theme", the check fails,
#     xfconf_proptree_add_property() returns NULL and the daemon
#     dereferences it -- xfconfd dies with SIGSEGV, and every client then
#     silently falls back to its built-in defaults.  We lost a whole
#     afternoon to a channel file written flat instead of nested.
def channel_paths(root):
    """Every property path xfconfd would build while reading a channel file.

    Mirrors the daemon: the path of a child is its parent's path plus
    "/" plus its own name, and the name is relative to the parent.
    """
    paths = []

    def walk(node, cur_path):
        for child in node:
            if child.tag != "property":
                continue
            full = cur_path + "/" + (child.get("name") or "")
            paths.append(full)
            walk(child, full)

    walk(root, "")
    return paths


def prop_name_valid(path):
    """The daemon's own rule, PROP_NAME_IS_VALID."""
    return path.startswith("/") and len(path) > 1 and "//" not in path


for label, profile in (("xfwm4", xfce.XFWm4_PROFILE),
                       ("xfce4-panel", xfce.PANEL_PROFILE)):
    try:
        channel = ET.fromstring(profile)
    except ET.ParseError as e:
        errors.append("the %s profile is not valid XML: %s" % (label, e))
        continue
    for path in channel_paths(channel):
        if not prop_name_valid(path):
            errors.append("the %s profile builds the invalid path %r -- "
                          "xfconfd would segfault reading it and every "
                          "client would fall back to its defaults"
                          % (label, path))

try:
    wm_channel = ET.fromstring(xfce.XFWm4_PROFILE)
    if wm_channel.tag != "channel" or wm_channel.get("name") != "xfwm4":
        errors.append("the xfwm4 profile is not an xfwm4 channel")
    props = {p.get("name"): p.get("value")
             for p in wm_channel.iter("property")
             if p.get("type") == "string"}
    if props.get("theme") != xfce.THEME:
        errors.append("the xfwm4 profile does not set the theme to %r"
                      % xfce.THEME)
    bools = {p.get("name"): p.get("value")
             for p in wm_channel.iter("property")
             if p.get("type") == "bool"}
    if bools.get("use_compositing") != "false":
        errors.append("the xfwm4 profile leaves the compositor on -- xfwm4 "
                      "repaints the root window and the background is lost")
    # the theme has to be under /general, where xfwm4 looks for it
    if "/general/theme" not in channel_paths(wm_channel):
        errors.append("the xfwm4 profile has no /general/theme property")
    if "/general/use_compositing" not in channel_paths(wm_channel):
        errors.append("the xfwm4 profile has no /general/use_compositing "
                      "property")
except ET.ParseError as e:
    errors.append("the xfwm4 profile is not valid XML: %s" % e)

try:
    deb = tarball_deb("xfwm4")
    if deb is not None:
        names = deb_names(deb)
        if "./usr/share/themes/%s/xfwm4/themerc" % xfce.THEME not in names:
            errors.append("the deb ships no %s theme -- xfwm4 would fall back"
                          % xfce.THEME)
except Exception as e:                        # noqa: BLE001 - report, do not crash
    errors.append("could not check the deb's themes: %s" % e)

def deb_names_any(data):
    """Every file name in a .deb, whatever its payload is compressed with."""
    try:
        return deb_names(data)
    except Exception:                        # noqa: BLE001 - zstd payload
        script = HERE.parent / ".work" / "tarls.js"
        if not script.exists():
            raise
        with tempfile.NamedTemporaryFile(suffix=".deb", delete=False) as fh:
            fh.write(data)
            deb_path = fh.name
        out = subprocess.run(["node", str(script), deb_path],
                             check=True, capture_output=True, text=True)
        names = []
        for line in out.stdout.splitlines():
            line = line.strip()
            if line.startswith("f "):
                names.append(line[2:].split(" (")[0])
        return names


# 14. the file manager's menu entry
#
#     The deb's own .desktop says "Exec=thunar %F", which works only because
#     the panel's PATH happens to have our prefix in it.  We write our own
#     with an absolute path instead.  It also has to carry a category the
#     menu spec includes, or garcon loads the entry and hides it.
desktop = {}
for line in xfce.THUNAR_DESKTOP.splitlines():
    if "=" in line:
        key, value = line.split("=", 1)
        desktop[key] = value
if desktop.get("Type") != "Application":
    errors.append("the thunar entry is not an Application")
if not desktop.get("Exec", "").startswith(xfce.PREFIX + "/"):
    errors.append("the thunar entry runs %r -- it has to be the copy under %s"
                  % (desktop.get("Exec"), xfce.PREFIX))
if not desktop.get("Icon"):
    errors.append("the thunar entry has no icon")
menu_cats = [c.text for c in ET.fromstring(xfce.MENU_XML).iter("Category")]
# An entry shows up if it carries one of the menu spec's categories -- and
# only once, so it must not match two of them.
matched = [c.strip() for c in desktop.get("Categories", "").split(";")
           if c.strip() and c.strip() in menu_cats]
if not matched:
    errors.append("the thunar entry is in none of the menu spec's categories "
                  "%r -- garcon would hide it" % menu_cats)
if len(matched) > 1:
    errors.append("the thunar entry matches %r -- garcon would list it twice"
                  % matched)

# 15. the D-Bus service file
service = dict(l.split("=", 1) for l in xfce.THUNAR_SERVICE.splitlines() if "=" in l)
if service.get("Name") != "org.freedesktop.FileManager1":
    errors.append("the thunar D-Bus service does not own "
                  "org.freedesktop.FileManager1")
if not service.get("Exec", "").startswith(xfce.PREFIX + "/"):
    errors.append("the thunar D-Bus service runs %r -- /usr is read-only and "
                  "has no Thunar in it" % service.get("Exec"))

# 16. the tarball has to carry the file manager and what it links against
#
#     The image has GTK3, glib, cairo, pango, atk, gdk-pixbuf, gudev, ICE
#     and SM.  It does not have libnotify4 or libthunarx-3-0, and it has no
#     thunar at all.
for fragment in ("thunar_", "thunar-data_", "libthunarx-3-0_", "libnotify4_"):
    if tarball_deb(fragment) is None:
        errors.append("the tarball has no %s deb -- the file manager cannot "
                      "run without it" % fragment)
try:
    deb = tarball_deb("thunar_")
    if deb is not None and "./usr/bin/thunar" not in deb_names_any(deb):
        errors.append("the thunar deb does not ship /usr/bin/thunar")
    deb = tarball_deb("thunar-data_")
    if deb is not None:
        icons = [n for n in deb_names_any(deb) if n.endswith("org.xfce.thunar.png")]
        if not icons:
            errors.append("thunar-data ships no org.xfce.thunar.png -- the menu "
                          "entry would have no icon")
except Exception as e:                        # noqa: BLE001 - report, do not crash
    errors.append("could not look inside the thunar debs: %s" % e)

# 17. the clipboard tool
#
#     xsel is how a container hands text to the X CLIPBOARD selection, which
#     is the only channel the browser's VNC client reads out of the X server.
#     Nothing in the image can do this: xdotool types and clicks, but it
#     cannot own a selection, and xclip is not installed either.
#
#     xsel needs only libc and libX11, both of which the image has, so it
#     drops straight into /opt/xfce without any library debs of its own.
if tarball_deb("xsel_") is None:
    errors.append("the tarball has no xsel deb -- the container cannot set the "
                  "X CLIPBOARD selection")
try:
    deb = tarball_deb("xsel_")
    if deb is not None:
        if "./usr/bin/xsel" not in deb_names_any(deb):
            errors.append("the xsel deb does not ship /usr/bin/xsel")
        else:
            binary = deb_member(deb, "./usr/bin/xsel")
            needed = sorted(set(re.findall(rb"lib[\w.+-]*\.so[\d.]*", binary)))
            names = {n.decode() for n in needed}
            extra = {n for n in names
                     if not n.startswith(("libc.so", "libX11.so", "libdl.so",
                                         "libpthread.so", "libm.so"))}
            if extra:
                errors.append("xsel wants libraries the image may not have: %r"
                              % sorted(extra))
            print("xsel needs: %r" % names)
except Exception as e:                        # noqa: BLE001 - report, do not crash
    errors.append("could not look inside the xsel deb: %s" % e)

# 18. the clipboard bridge in the script
#
#     The browser's canvas is an RFB client of the platform's display :1, and
#     the platform's client turns a ServerCutText into a CustomEvent
#     ("clipboard").  So the container publishes to the browser by owning
#     :1's CLIPBOARD selection -- which is what publish_clipboard() does.
#
#     The check is that the script actually calls xsel with -b -i (own the
#     CLIPBOARD, read the text from stdin) and with -n (do not fork, so the
#     script can see when the selection is lost and republish).
if not hasattr(xfce, "publish_clipboard"):
    errors.append("the script has no publish_clipboard() -- the container "
                  "never publishes anything to the browser")
else:
    pub = next((n for n in ast.walk(tree)
                if isinstance(n, ast.FunctionDef)
                and n.name == "publish_clipboard"), None)
    flags = set()
    if pub is not None:
        for node in ast.walk(pub):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                flags.add(node.value)
    for flag, why in (("-b", "operate on the CLIPBOARD, not PRIMARY"),
                      ("-i", "read the text from stdin"),
                      ("-n", "stay in the foreground, so the script can tell "
                             "when the selection is lost")):
        if flag not in flags:
            errors.append("publish_clipboard does not pass %s to xsel -- %s"
                          % (flag, why))

if errors:
    print("FAIL")
    for e in errors:
        print("  -", e)
    sys.exit(1)
print("ok: xfce.py passes 18 static checks")
