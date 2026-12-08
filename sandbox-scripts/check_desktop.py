"""Static check for desktop.py -- stdlib only, no X server needed.

Every bug that actually cost time here was a static mistake, so check them statically:

  1. subprocess args must be str -- a bare int literal (``-fs 11``) raises TypeError
     inside the Tk callback, and the menu item silently does nothing.
  2. Menus must be posted on ``<ButtonRelease-1>``; a ``<Button-1>``-posted popup is
     unmapped by the same button's release, so no item can ever be clicked.
  3. Every name a menu entry calls must exist.

Run: python sandbox-scripts/check_desktop.py
"""
import ast
import pathlib
import sys

SRC = pathlib.Path(__file__).with_name("desktop.py")
text = SRC.read_text(encoding="utf-8")
tree = ast.parse(text)
errors = []

# 1. no int literals in subprocess arguments
for node in ast.walk(tree):
    if not isinstance(node, ast.Call):
        continue
    fname = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
    if fname not in ("spawn", "Popen"):
        continue
    args = list(node.args) + [kw.value for kw in node.keywords]
    for a in args:
        if isinstance(a, ast.Constant) and isinstance(a.value, int) and not isinstance(a.value, bool):
            errors.append("line %d: int literal %r passed to %s() -- Popen needs str" % (
                node.lineno, a.value, fname))

# 2. menu bindings
def calls(fn, name):
    return any(isinstance(n, ast.Call) and getattr(n.func, "attr", None) == name
               for n in ast.walk(fn))


binds = {}
for node in ast.walk(tree):
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "bind":
        if node.args and isinstance(node.args[0], ast.Constant):
            binds.setdefault(node.args[0].value, []).append(node)

press_popup = [n for n in binds.get("<Button-1>", []) if calls(n.args[1], "tk_popup")]
if press_popup:
    errors.append("line %d: menu posted on <Button-1> -- the button's release unmaps it"
                  % press_popup[0].lineno)
if not [n for n in binds.get("<ButtonRelease-1>", []) if calls(n.args[1], "tk_popup")]:
    errors.append("no <ButtonRelease-1> binding that posts the menu")
if not [n for n in binds.get("<Button-1>", [])
        if isinstance(n.args[1], ast.Lambda)
        and isinstance(n.args[1].body, ast.Constant)
        and n.args[1].body.value == "break"]:
    errors.append("no <Button-1> binding to 'break': the press would post a second popup")

# 3. every name used by MENUS resolves
defined = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}
defined |= {t.id for n in tree.body if isinstance(n, ast.Assign) for t in n.targets
            if isinstance(t, ast.Name)}
menus = next((n for n in tree.body if isinstance(n, ast.Assign)
              and any(getattr(t, "id", "") == "MENUS" for t in n.targets)), None)
if menus is None:
    errors.append("MENUS not found")
else:
    for node in ast.walk(menus):
        if isinstance(node, ast.Name) and node.id not in defined and node.id != "None":
            errors.append("MENUS references undefined name %r" % node.id)

if errors:
    print("FAIL")
    for e in errors:
        print("  -", e)
    sys.exit(1)
print("ok: desktop.py passes %d static checks" % 3)
