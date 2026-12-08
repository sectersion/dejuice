"""Static check for nested.py -- stdlib only, no container needed.

The nested desktop is a menu of shell commands run inside the sandbox, so the
failure mode is always the same: a command names a binary that is not in the
image, and the menu item dies silently inside a callback.

  1. Every binary a menu entry runs must exist in the sandbox image.
     (Measured inventory -- see research/25-nested-desktop.md.)
  2. The fluxbox config we write must not be the platform's kiosk one: a
     toolbar and no force-maximization are the whole point.
  3. No int literal may reach subprocess args -- Popen needs str, and an int
     raises TypeError inside the callback.
  4. Every shell command we build must have balanced quotes. An apostrophe
     inside a quoted argument closes that quote: `sh` then dies with
     "Unterminated quoted string" and xterm takes the window down with it.
     (This is a real bug we shipped once -- see research/25.)

Run: python sandbox-scripts/check_nested.py
"""
import ast
import pathlib
import re
import sys

# Measured inside the graphics container on 2026-12-07 (tools/gshell.js).
IMAGE_BINARIES = {
    "X", "Xvfb", "Xvnc", "Xtigervnc", "ar", "apt", "apt-get", "bash", "cc",
    "cp", "dash", "dpkg", "dpkg-deb", "env", "fluxbox", "fluxbox-remote",
    "gcc", "gzip", "java", "javac", "make", "node", "npm", "pkg-config",
    "pkill", "pgrep", "python3", "sh", "setsid", "tar", "tigervncserver",
    "vncconfig", "vncviewer", "websockify", "wmctrl", "x11vnc", "xauth",
    "xdpyinfo", "xdotool", "xhost", "xmessage", "xmodmap", "xprop", "xrandr",
    "xrdb", "xsetroot", "xwininfo", "xterm", "xz",
}

SRC = pathlib.Path(__file__).with_name("nested.py")
text = SRC.read_text(encoding="utf-8")
tree = ast.parse(text)
errors = []

def str_of(node):
    """The string behind an expression, if it is a literal.

    `"..." % {...}` is a BinOp, so look through it to the template.
    """
    if isinstance(node, ast.BinOp) and isinstance(node.left, ast.Constant):
        node = node.left
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def const_of(name):
    """The template string behind a module-level constant.

    Both MENU and INIT are `"..." % {...}`, so the value is a BinOp, not a
    Constant -- look through it to the template.
    """
    for n in tree.body:
        if not (isinstance(n, ast.Assign)
                and any(getattr(t, "id", "") == name for t in n.targets)):
            continue
        value = n.value
        if isinstance(value, ast.BinOp) and isinstance(value.left, ast.Constant):
            value = value.left
        if isinstance(value, ast.Constant):
            return value.value
    return ""


menu_const = const_of("MENU")

# 1. every command in a menu entry names a binary we know is in the image
for cmd in re.findall(r"\{([^}]*)\}", menu_const):
    binary = cmd.strip().split()[0] if cmd.strip() else ""
    if binary and binary not in IMAGE_BINARIES:
        errors.append("menu entry runs %r, which is not in the image" % binary)

# 2. not the kiosk config
init_const = const_of("INIT")
for wanted in ("session.screen0.toolbar.visible: true",
               "session.screen0.fullMaximization: false",
               "rootmenu"):
    if wanted not in init_const:
        errors.append("fluxbox init is missing %r" % wanted)

# 2b. the keys file replaces fluxbox's defaults, so it must not be empty
if "Mouse3 :RootMenu" not in const_of("KEYS"):
    errors.append("keys file has no desktop right-click binding")

# 3. no int literals in subprocess arguments
shell_scripts = []
for node in ast.walk(tree):
    if not isinstance(node, ast.Call):
        continue
    fname = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
    if fname not in ("spawn", "spawn_on", "Popen"):
        continue
    args = list(node.args) + [kw.value for kw in node.keywords]
    for a in args:
        if isinstance(a, ast.Constant) and isinstance(a.value, int) and not isinstance(a.value, bool):
            errors.append("line %d: int literal %r passed to %s() -- Popen needs str" % (
                node.lineno, a.value, fname))
    # `sh -c <script>`: the script is a single argv element.
    for i, a in enumerate(args):
        if isinstance(a, ast.Constant) and a.value == "-c" and i >= 1:
            prev = args[i - 1]
            if isinstance(prev, ast.Constant) and prev.value == "sh" and i + 1 < len(args):
                script = str_of(args[i + 1])
                if script is not None:
                    shell_scripts.append((node.lineno, script))

# 4. balanced quotes in every shell command
for where, cmd in shell_scripts + [("menu", c) for c in re.findall(r"\{([^}]*)\}", menu_const)]:
    for quote in ("'", '"'):
        if cmd.count(quote) % 2:
            errors.append("%s: unbalanced %s in %r" % (where, quote, cmd[:80]))

if errors:
    print("FAIL")
    for e in errors:
        print("  -", e)
    sys.exit(1)
print("ok: nested.py passes 4 static checks")
