#!/usr/bin/env bash
# Cross-build buildhere/SentientWorldSim.exe on Linux:
#   1. compile the launcher with MinGW-w64 (icon + version info)
#   2. append the payload (official CPython 3.12 Windows runtime + the game)
#
#   tools/build_windows.sh <path to the python 3.12 NuGet 'tools' folder>
#
# Get the runtime from https://www.nuget.org/packages/python/3.12.10 (a .nupkg is a zip;
# its 'tools' folder holds python.exe, python312.dll, DLLs/ and Lib/).
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(dirname "$HERE")"
RUNTIME="${1:?usage: tools/build_windows.sh <python-nuget-tools-folder>}"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
python3 "$HERE/launcher/make_icon.py" "$WORK/icon.ico"
cp "$HERE/launcher/launcher.rc" "$WORK/"
(cd "$WORK" && x86_64-w64-mingw32-windres launcher.rc -O coff -o res.o)
x86_64-w64-mingw32-gcc -O2 -s -municode -o "$WORK/launcher.exe" "$HERE/launcher/launcher.c" "$WORK/res.o" -lshell32
python3.12 "$HERE/build_windows.py" --runtime "$RUNTIME" --launcher "$WORK/launcher.exe" --out "$ROOT/buildhere/SentientWorldSim.exe"
