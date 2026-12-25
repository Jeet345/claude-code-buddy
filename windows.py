#!/usr/bin/env python3
"""Is something full-screen, so he should get out of the way?

One question, asked every second on the main loop, so it must not fork and must
not hang. libwnck answers it from its own event-driven cache when its typelib is
installed; without it, the shape of the active window does.

Native Wayland windows are not visible to an XWayland client, so a full-screen
one of those cannot be detected.
"""

import gi

gi.require_version("Gdk", "3.0")
from gi.repository import Gdk  # noqa: E402

# A full-screen terminal or editor is where the sessions are, not a film.
TERMINALS = ("ghostty", "ptyxis", "terminal", "konsole", "kitty", "alacritty", "wezterm", "foot",
             "xterm", "rxvt", "tilix", "terminator", "guake", "tilda", "warp", "rio", "tabby",
             "hyper", "code", "codium", "cursor", "windsurf", "zed", "jetbrains")


def fullscreen_window():
    """XID of the active window if it is full-screen, 0 if not, None if unknown.

    Main-loop only, and cheap enough to ask every second: no thread and no
    fork. Without libwnck the answer is the shape of the window: one covering
    its whole monitor, top bar included, is full-screen - a maximized one stops
    at the panels.
    """
    try:
        wnck = _wnck_screen()
        if wnck is not None:
            w = wnck.get_active_window()
            return w.get_xid() if w is not None and w.is_fullscreen() else 0
        screen = Gdk.Screen.get_default()
        active = screen.get_active_window() if screen is not None else None
        if active is None:
            return None
        frame = active.get_frame_extents()
        display = Gdk.Display.get_default()
        if hasattr(display, "get_monitor_at_window"):
            mon = display.get_monitor_at_window(active).get_geometry()
        else:  # pragma: no cover - GTK < 3.22
            mon = screen.get_monitor_geometry(screen.get_monitor_at_window(active))
        covers = (frame.x <= mon.x and frame.y <= mon.y
                  and frame.x + frame.width >= mon.x + mon.width
                  and frame.y + frame.height >= mon.y + mon.height)
        return active.get_xid() if covers else 0
    except Exception:
        return None


def is_terminal(xid):
    """Does this window belong to a terminal or an editor? By the name of its
    application, so it is only a guess; False without libwnck."""
    try:
        wnck = _wnck_screen()
        for w in wnck.get_windows() if wnck is not None else ():
            if w.get_xid() == xid:
                words = f"{w.get_class_group_name()} {w.get_class_instance_name()}".lower()
                parts = words.replace("-", " ").replace(".", " ").replace("_", " ").split()
                return any(t in parts for t in TERMINALS)
    except Exception:
        pass
    return False


_wnck = None


def _wnck_screen():
    """The libwnck screen, created once; False is cached when there is none."""
    global _wnck
    if _wnck is None:
        try:
            import gi as _gi
            _gi.require_version("Wnck", "3.0")
            from gi.repository import Wnck
            _wnck = Wnck.Screen.get_default() or False
            if _wnck:
                _wnck.force_update()
        except (ImportError, ValueError):
            _wnck = False
    return _wnck or None
