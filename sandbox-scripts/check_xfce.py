"""Static check for xfce.py -- stdlib only, no container needed.

The risky part of shipping XFCE is the ELF patch: xfwm4 has its config
directory baked in as a NUL-terminated string, and we overwrite it in place
with a shorter path.  If the replacement is longer than the original we
corrupt the bytes after it; if it is not NUL-terminated the binary reads
past it; if the path occurs twice and we only fix one, the WM still looks
in the read-only /usr.  Check all of that, on a synthetic file and on the
real binary when the tarball is around.

  1. NEW_PATH fits inside OLD_PATH and is NUL-terminated.
  2. Patching a synthetic file replaces every copy and changes no length.
  3. The same patch on the real xfwm4 leaves an intact ELF with the new path.
  4. No int literal may reach subprocess args -- Popen needs str.
  5. spawn_env really spawns -- it used to hand Popen the env keyword twice
     and die with TypeError, which is only visible when the code runs.

Run: python sandbox-scripts/check_xfce.py
"""
import ast
import importlib.util
import io
import pathlib
import sys
import tarfile
import tempfile

HERE = pathlib.Path(__file__).parent
spec = importlib.util.spec_from_file_location("xfce", HERE / "xfce.py")
xfce = importlib.util.module_from_spec(spec)
spec.loader.exec_module(xfce)

errors = []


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
with tempfile.TemporaryDirectory() as tmp:
    fake = pathlib.Path(tmp) / "fake"
    stub = pathlib.Path(tmp) / "stub"
    stub.write_bytes(b"stub")
    original = b"junk" + xfce.OLD_PATH + b"tail" + xfce.OLD_PATH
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
TARBALL = HERE.parent / ".work" / "xfce-debs.tar.gz"
if TARBALL.exists():
    try:
        with tarfile.open(TARBALL) as tf:
            debname = next((m.name for m in tf.getmembers()
                            if m.name.endswith(".deb") and "xfwm4" in m.name), None)
            deb = tf.extractfile(debname).read()
        real = deb_member(deb, "./usr/bin/xfwm4")
    except Exception as e:                        # noqa: BLE001 - report, do not crash
        errors.append("could not pull xfwm4 out of the tarball: %s" % e)
    else:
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
            if n < 1:
                errors.append("real binary had no copy of the path to patch")
            print("real xfwm4: patched %d occurrence(s), %d bytes" % (n, len(blob)))
else:
    print("note: %s not present -- skipped the real-binary check" % TARBALL)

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

if errors:
    print("FAIL")
    for e in errors:
        print("  -", e)
    sys.exit(1)
print("ok: xfce.py passes 5 static checks")
