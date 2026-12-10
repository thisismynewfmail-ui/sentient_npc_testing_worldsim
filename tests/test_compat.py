"""The game must run on Python 3.10 and newer: `python main.py` is documented for 3.10+, build.bat
accepts 3.10+, and the cross-built exe ships the game as source for its bundled 3.12 runtime.

    python tests/test_compat.py         (a few seconds)

1. Every file of the game parses with the Python 3.10 grammar (no `except*`, `type` statements or
   type-parameter lists).
2. No f-string uses what only Python 3.12 allows (PEP 701): a quote of the enclosing kind, a
   backslash or a comment inside a replacement field. ast's feature_version does not catch these,
   so the tokens are read directly (on 3.12+, where f-strings are tokenized piece by piece).
3. Any older interpreter found on PATH (python3.10, python3.11, python3.12) compiles every file and
   imports every module of the game.
"""
import ast
import os
import shutil
import subprocess
import sys
import tokenize

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
fails = 0


def check(cond, what):
    global fails
    print(("ok   " if cond else "FAIL ") + what)
    if not cond:
        fails += 1


def game_files():
    out = [os.path.join(ROOT, "main.py"), os.path.join(ROOT, "tools", "build_windows.py")]
    for d, dirs, fs in os.walk(os.path.join(ROOT, "sentient")):
        dirs[:] = [x for x in dirs if x != "__pycache__"]
        out += [os.path.join(d, f) for f in fs if f.endswith(".py")]
    return sorted(out)


def pep701_uses(path):
    """(line, what) for every f-string feature newer than 3.11 in the file (needs Python 3.12+)."""
    found = []
    stack = []   # opening quotes ('"', "'", '"""' or "'''") of the f-strings we are inside

    def clashes(quote):
        # before 3.12 a literal inside a replacement field ended the enclosing string if it used the
        # same quote character (a triple-quoted string is only ended by its own triple quote)
        return any(quote[0] == q[0] and (len(q) == 1 or quote.startswith(q)) for q in stack)

    with open(path, "rb") as f:
        toks = list(tokenize.tokenize(f.readline))
    for t in toks:
        name = tokenize.tok_name[t.type]
        if name == "FSTRING_START":
            q = t.string.lstrip("rRfFbBuU")
            if stack and clashes(q):
                found.append((t.start[0], "an f-string nested in an f-string with the same quotes"))
            stack.append(q)
        elif name == "FSTRING_END":
            if stack:
                stack.pop()
        elif stack:
            if name == "STRING":
                body = t.string.lstrip("rRbBuU")
                if clashes(body[:3] if body[:3] in ('"""', "'''") else body[:1]):
                    found.append((t.start[0], "a string with the enclosing f-string's quotes inside it"))
                elif "\\" in t.string:
                    found.append((t.start[0], "a backslash inside an f-string's replacement field"))
            elif name == "COMMENT":
                found.append((t.start[0], "a comment inside an f-string"))
            elif name != "FSTRING_MIDDLE" and "\\" in t.string:
                found.append((t.start[0], "a backslash inside an f-string's replacement field"))
    return found


def main():
    files = game_files()
    bad = []
    for p in files:
        with open(p, "rb") as f:
            src = f.read()
        try:
            ast.parse(src, p, feature_version=(3, 10))
        except SyntaxError as e:
            bad.append("%s:%s %s" % (os.path.relpath(p, ROOT), e.lineno, e.msg))
    check(not bad, "%d files parse with the Python 3.10 grammar%s" % (len(files), (": " + "; ".join(bad[:5])) if bad else ""))

    if sys.version_info >= (3, 12):
        uses = []
        for p in files:
            uses += ["%s:%d %s" % (os.path.relpath(p, ROOT), ln, what) for ln, what in pep701_uses(p)]
        check(not uses, "no f-string needs Python 3.12%s" % ((": " + "; ".join(uses[:5])) if uses else ""))
    else:
        print("skip f-string token check (needs Python 3.12+ to tokenize f-strings; this interpreter compiles them itself)")

    probe = (
        "import os, sys, importlib\n"
        "root = sys.argv[1]; sys.path.insert(0, root); sys.dont_write_bytecode = True\n"
        "files = [l.strip() for l in sys.stdin if l.strip()]\n"
        "for p in files:\n"
        "    compile(open(p, 'rb').read(), p, 'exec', dont_inherit=True)\n"
        "mods = []\n"
        "for p in files:\n"
        "    rel = os.path.relpath(p, root)\n"
        "    if rel.startswith('sentient'):\n"
        "        m = rel[:-3].replace(os.sep, '.')\n"
        "        mods.append(m[:-9] if m.endswith('.__init__') else m)\n"
        "for m in mods:\n"
        "    importlib.import_module(m)\n"
        "print(len(files), len(mods))\n")
    tried = 0
    for exe in ("python3.10", "python3.11", "python3.12"):
        path = shutil.which(exe)
        if not path:
            continue
        tried += 1
        r = subprocess.run([path, "-c", probe, ROOT], input="\n".join(files), capture_output=True, text=True, timeout=300)
        tail = (r.stdout + r.stderr).strip().splitlines()[-3:]
        check(r.returncode == 0, "%s compiles every file and imports every module (%s)" % (exe, " | ".join(tail)))
    if not tried:
        print("skip no python3.10/3.11/3.12 on PATH to try the game with")
    print("ALL OK" if not fails else "%d FAILED" % fails)
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
