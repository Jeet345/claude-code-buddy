#!/usr/bin/env python3
"""Getting out of the way of a full-screen window, and not of a terminal.

    python3 test_windows.py

No display: libwnck is stood in for. test_roam.py drives the hiding itself.
"""

import sys
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent))
import windows  # noqa: E402

PASS, FAILED = 0, []


def check(label, got, want):
    global PASS
    if got == want:
        PASS += 1
    else:
        FAILED.append(f"{label}\n     got  {got!r}\n     want {want!r}")


def window(xid, group="", instance="", full=False):
    return NS(get_xid=lambda: xid, is_fullscreen=lambda: full,
              get_class_group_name=lambda: group, get_class_instance_name=lambda: instance)


def screen(*windows_, active=None):
    return NS(get_windows=lambda: list(windows_), get_active_window=lambda: active)


for group, instance, want in [
    ("com.mitchellh.ghostty", "ghostty", True), ("Gnome-terminal", "gnome-terminal-server", True),
    ("org.gnome.Ptyxis", "ptyxis", True), ("kitty", "kitty", True), ("Code", "code", True),
    ("jetbrains-idea", "jetbrains-idea", True), ("XTerm", "xterm", True),
    ("vlc", "vlc", False), ("Google-chrome", "google-chrome", False), ("Barcode", "barcode", False),
    ("", "", False), (None, None, False),
]:
    with patch.object(windows, "_wnck_screen", return_value=screen(window(7, group, instance))):
        check(f"{group}: terminal or editor?", windows.is_terminal(7), want)

with patch.object(windows, "_wnck_screen", return_value=screen(window(7, "kitty"))):
    check("a window nobody lists is not one", windows.is_terminal(8), False)
with patch.object(windows, "_wnck_screen", return_value=None):
    check("without libwnck nobody is", windows.is_terminal(7), False)
with patch.object(windows, "_wnck_screen", side_effect=RuntimeError("gone")):
    check("and trouble is no reason to fall over", windows.is_terminal(7), False)

for active, want in ((window(9, full=True), 9), (window(9), 0), (None, 0)):
    with patch.object(windows, "_wnck_screen", return_value=screen(active=active)):
        check("full-screen window", windows.fullscreen_window(), want)

# He can no longer reach for anybody's window, and the hook no longer looks.
for gone in ("focus", "find", "focus_remembered", "ancestry", "started"):
    check(f"windows.{gone} is gone", hasattr(windows, gone), False)
check("notify.sh records no processes",
      "PPID" in (Path(__file__).parent / "notify.sh").read_text(), False)

print(f"\n{PASS} passed, {len(FAILED)} failed")
for f in FAILED:
    print("  FAIL " + f)
sys.exit(1 if FAILED else 0)
