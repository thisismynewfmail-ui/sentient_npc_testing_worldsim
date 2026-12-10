SENTIENT WORLD: RUST & BLOOM
============================

PLAY
----
Double-click SentientWorldSim.exe.

  * A console window opens (the world server) and your browser opens the game at
    http://127.0.0.1:8765/ (the next free port is used if that one is taken).
  * Keep the console window open while you play. Closing it, or "Quit" in the main
    menu, saves the world and stops the server.
  * The first start unpacks the bundled Python runtime and game files once to
    %LOCALAPPDATA%\SentientWorldSim\ (about 40 MB). Later starts are instant.
  * Your worlds, settings and favourite NPC are stored next to the exe in
    SentientWorldData\ (copy that folder to back up or move your saves).
  * Use a current Chrome, Edge or Firefox with hardware acceleration (WebGL2).

Windows SmartScreen may warn about an unrecognised app the first time because the
program is not code-signed: choose "More info" -> "Run anyway".

Nothing is sent anywhere except to the LLM endpoint you configure in
Settings -> AI / LLM (default http://10.0.0.125:5080/v1). Without a reachable LLM the
people of the world still think, talk and write using their built-in behaviour.

REBUILD THE EXE YOURSELF
------------------------
Double-click build.bat (needs Python 3.10+ from python.org). It creates a private
environment in buildhere\.venv, installs PyInstaller there and writes a fresh
single-file SentientWorldSim.exe into this folder.

The included SentientWorldSim.exe was cross-built on Linux with
tools/build_windows.sh: a small C launcher (tools/launcher/launcher.c, MinGW-w64)
carrying the official CPython 3.12.10 runtime for Windows and the game as a
compressed payload. Both builds run the same game.

To refresh the game inside the included exe from your copy of the source (any OS,
any Python 3, no compiler or download needed):

    python tools/build_windows.py --reuse buildhere/SentientWorldSim.exe

It keeps the launcher and the Python runtime and packs the current main.py,
sentient\ and web\ beside them. A rebuilt exe unpacks into a fresh folder under
%LOCALAPPDATA%\SentientWorldSim\ on its first start; your worlds in
SentientWorldData\ are not touched.

RUN FROM SOURCE (any OS)
------------------------
    python main.py            (Python 3.10+, no extra packages needed)
    python main.py --help     (port, data folder, no-browser ...)
