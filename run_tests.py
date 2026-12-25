#!/usr/bin/env python3
"""Every test suite at once, off-screen, away from the real buddy.

    python3 run_tests.py            all of them
    python3 run_tests.py roam mod   only test_roam.py and test_mod.py

The suites run on a throwaway copy of the folder with a throwaway DECK_GUY_HOME
each, so they cannot touch prefs.json, pos.json or a running daemon. The ones
that build a window draw on GTK's Broadway backend when `broadwayd` is
installed, so nothing appears on the desktop and none is needed (CI has none).
The mod's own tests run too when a `claude` that has `plugin test` is on PATH.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
TIMEOUT = 170
SKIP = shutil.ignore_patterns(".git", "__pycache__", "daemon.*", "*.log", "prefs.json", "pos.json")


def broadway(tmp):
    """(process, env) for a private Broadway display, or (None, {})."""
    exe = shutil.which("broadwayd") or shutil.which("gtk3-broadwayd")
    if not exe:
        return None, {}
    display = f":{90 + os.getpid() % 100}"
    proc = subprocess.Popen([exe, "--address", "127.0.0.1", display],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(0.7)
    if proc.poll() is not None:
        return None, {}
    return proc, {"GDK_BACKEND": "broadway", "BROADWAY_DISPLAY": display,
                  "DECK_GUY_SCREEN": "1920x1080"}


def main():
    want = sys.argv[1:]
    tmp = Path(tempfile.mkdtemp(prefix="deckguy-tests-"))
    copy = tmp / "repo"
    shutil.copytree(HERE, copy, ignore=SKIP)
    server, extra = broadway(tmp)
    env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")}
    env.update(extra)

    jobs = {}
    for path in sorted(copy.glob("test_*.py")):
        name = path.stem[5:]
        if not want or name in want:
            jobs[name] = [sys.executable, str(path)]
    claude = shutil.which("claude")
    if claude and (not want or "plugin" in want):
        jobs["plugin"] = [claude, "plugin", "test", str(copy / "mod" / "deck-buddy")]

    running = {}
    for name, argv in jobs.items():
        home = tmp / f"home-{name}"
        home.mkdir()
        out = open(tmp / f"{name}.out", "w+")
        e = dict(env) if name == "plugin" else dict(env, DECK_GUY_HOME=str(home))
        running[name] = (subprocess.Popen(argv, cwd=copy, env=e, stdout=out,
                                          stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL), out)
    bad = 0
    deadline = time.time() + TIMEOUT
    try:
        for name, (proc, out) in running.items():
            try:
                code = proc.wait(max(1, deadline - time.time()))
            except subprocess.TimeoutExpired:
                proc.kill()
                code = "timed out"
            out.seek(0)
            lines = out.read().strip().splitlines()
            print(f"{'ok  ' if code == 0 else 'FAIL'} {name:<13} {lines[-1] if code == 0 and lines else code}")
            if code != 0:
                bad += 1
                print("\n".join("     " + line for line in lines[-15:]))
    finally:
        if server:
            server.terminate()
        shutil.rmtree(tmp, ignore_errors=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
