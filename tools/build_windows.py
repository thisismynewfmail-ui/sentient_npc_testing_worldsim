"""Assemble buildhere/SentientWorldSim.exe without needing Windows.

The executable is the small C launcher (tools/launcher, cross-compiled with MinGW-w64) with a
ZIP payload appended:
    BUILD_ID
    runtime/   the official CPython 3.12 for Windows x64 (python.exe, python312.dll, DLLs/*.pyd,
               the standard library compiled to bytecode in python312.zip, a ._pth file)
    app/       main.py, the sentient package and the web client
followed by a trailer:  <u64 offset> <u64 size> "SWPAYLD1".

    python3.12 tools/build_windows.py --runtime <python nuget 'tools' folder> --launcher launcher.exe
              [--out buildhere/SentientWorldSim.exe]

Must run under Python 3.12 so the bytecode matches the bundled 3.12 runtime.
On Windows itself, buildhere/build.bat builds a single-file exe with PyInstaller instead.
"""
import argparse
import hashlib
import io
import marshal
import os
import struct
import sys
import time
import zipfile
import importlib.util

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP_LIB = {"test", "idlelib", "tkinter", "turtledemo", "ensurepip", "lib2to3", "site-packages", "venv", "__pycache__",
            "pydoc_data", "unittest", "turtle.py", "msilib", "__phello__"}
RUNTIME_FILES = ["python.exe", "pythonw.exe", "python312.dll", "python3.dll", "vcruntime140.dll", "vcruntime140_1.dll", "LICENSE.txt"]
SKIP_DLLS = {"_tkinter.pyd", "tcl86t.dll", "tk86t.dll", "_msi.pyd", "winsound.pyd", "_testcapi.pyd", "_testinternalcapi.pyd",
             "_testbuffer.pyd", "_testimportmultiple.pyd", "_testmultiphase.pyd", "_testsinglephase.pyd", "_testconsole.pyd",
             "_testclinic.pyd", "xxlimited.pyd", "xxlimited_35.pyd", "python.cat"}


def pyc_bytes(source, path):
    code = compile(source, path, "exec", dont_inherit=True, optimize=0)
    # PEP 552 unchecked-hash header: valid regardless of timestamps inside the archive
    flags = 0b01
    src_hash = importlib.util.source_hash(source)
    return importlib.util.MAGIC_NUMBER + struct.pack("<I", flags) + src_hash + marshal.dumps(code)


def build_stdlib(lib_dir):
    buf = io.BytesIO()
    n = 0
    skipped = []
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
        for dirpath, dirnames, filenames in os.walk(lib_dir):
            rel_dir = os.path.relpath(dirpath, lib_dir)
            parts = [] if rel_dir == "." else rel_dir.split(os.sep)
            if parts and parts[0] in SKIP_LIB:
                dirnames[:] = []
                continue
            dirnames[:] = sorted(d for d in dirnames if d not in SKIP_LIB and d != "__pycache__")
            for fn in sorted(filenames):
                if not parts and fn in SKIP_LIB:
                    continue
                full = os.path.join(dirpath, fn)
                arc = "/".join(parts + [fn])
                if fn.endswith(".py"):
                    with open(full, "rb") as f:
                        src = f.read()
                    try:
                        data = pyc_bytes(src, arc)
                    except SyntaxError:
                        skipped.append(arc)
                        continue
                    info = zipfile.ZipInfo(arc[:-3] + ".pyc", date_time=(2024, 1, 1, 0, 0, 0))
                    z.writestr(info, data)
                    n += 1
                elif not fn.endswith((".pyc", ".pyo", ".exe", ".bat", ".ps1", ".ico", ".chm")):
                    # data files some modules read at runtime (e.g. encodings tables live in .py; keep the rest)
                    info = zipfile.ZipInfo(arc, date_time=(2024, 1, 1, 0, 0, 0))
                    with open(full, "rb") as f:
                        z.writestr(info, f.read())
    return buf.getvalue(), n, skipped


def add_tree(z, src_root, arc_root, exts=None, skip_dirs=("__pycache__",)):
    count = 0
    for dirpath, dirnames, filenames in os.walk(src_root):
        dirnames[:] = sorted(d for d in dirnames if d not in skip_dirs and not d.startswith("."))
        for fn in sorted(filenames):
            if exts and not fn.endswith(exts):
                continue
            full = os.path.join(dirpath, fn)
            rel = os.path.relpath(full, src_root).replace(os.sep, "/")
            z.write(full, arc_root + "/" + rel)
            count += 1
    return count


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runtime", required=True, help="folder holding python.exe, python312.dll, DLLs/ and Lib/ (the NuGet 'tools' folder)")
    ap.add_argument("--launcher", required=True, help="the cross-compiled launcher .exe")
    ap.add_argument("--out", default=os.path.join(ROOT, "buildhere", "SentientWorldSim.exe"))
    args = ap.parse_args()
    if sys.version_info[:2] != (3, 12):
        sys.exit("Run this with Python 3.12 so the bytecode matches the bundled runtime (found %d.%d)." % sys.version_info[:2])
    rt = args.runtime
    t0 = time.time()
    stdlib, n_py, skipped = build_stdlib(os.path.join(rt, "Lib"))
    print("stdlib: %d modules compiled (%.1f MB), %d skipped" % (n_py, len(stdlib) / 1e6, len(skipped)))
    payload = io.BytesIO()
    with zipfile.ZipFile(payload, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        stamp = hashlib.sha1(stdlib[:4096] + str(time.time()).encode()).hexdigest()[:12]
        z.writestr("BUILD_ID", stamp)
        for fn in RUNTIME_FILES:
            p = os.path.join(rt, fn)
            if os.path.isfile(p):
                z.write(p, "runtime/" + fn)
            else:
                print("warning: runtime file missing:", fn)
        for fn in sorted(os.listdir(os.path.join(rt, "DLLs"))):
            if fn in SKIP_DLLS or not fn.lower().endswith((".pyd", ".dll")):
                continue
            z.write(os.path.join(rt, "DLLs", fn), "runtime/DLLs/" + fn)
        z.writestr("runtime/python312.zip", stdlib)
        # sys.path for the embedded interpreter (relative to python.exe); no site-packages
        z.writestr("runtime/python312._pth", "python312.zip\nDLLs\n.\n..\\app\n")
        z.write(os.path.join(ROOT, "main.py"), "app/main.py")
        n_app = add_tree(z, os.path.join(ROOT, "sentient"), "app/sentient", exts=(".py",))
        n_web = add_tree(z, os.path.join(ROOT, "web"), "app/web")
        for extra in ("README.md", "LICENSE"):
            if os.path.isfile(os.path.join(ROOT, extra)):
                z.write(os.path.join(ROOT, extra), "app/" + extra)
    data = payload.getvalue()
    with open(args.launcher, "rb") as f:
        launcher = f.read()
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "wb") as f:
        f.write(launcher)
        f.write(data)
        f.write(struct.pack("<QQ", len(launcher), len(data)) + b"SWPAYLD1")
    print("app: %d python files, %d web files" % (n_app, n_web))
    print("wrote %s  (%.1f MB: launcher %.0f KB + payload %.1f MB) in %.1fs" % (args.out, (len(launcher) + len(data) + 24) / 1e6,
                                                                             len(launcher) / 1e3, len(data) / 1e6, time.time() - t0))


if __name__ == "__main__":
    main()
