#!/usr/bin/env python3
"""Deck guy - a pixel creature that lives at the bottom of the screen.

    python3 guy.py --demo     cycle every state and costume, ignore hooks
    python3 guy.py            react to ~/.deck-guy/sessions/, written by notify.sh

Left-drag him to move (that also moves his patrol home). Click him to get a wave.
Hover him for the readout panel. Right-click for a menu.

Four layers, kept apart on purpose:

    Sprites    the baked atlas - frames, prop art, per-frame anchors. Dumb data.
    Creature   what he is doing and which frame that means. Knows no GTK.
    SessionStore  live Claude Code sessions on disk. Knows no GTK either.
    Deck       the window - compositing, input shape, interaction.

Creature is in creature.py. Deck is put together from pointer.py (clicks, menu),
readout.py (bubble, panel, badges) and crowd.py (the small ones).

What each state looks like is one table, moods.py. Adding an activity is an
outfit in costume.py, a timing in sprites.py and a row there.
"""

import argparse
import fcntl
import json
import math
import os
import random
import signal
import sys
import time
import traceback
from collections import deque
from pathlib import Path
from types import SimpleNamespace

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, GObject, Gtk  # noqa: E402

import vector  # noqa: E402

import cairo  # noqa: E402

# Pure data, no GTK. What each state looks like is one table, moods.py, so that
# the daemon and preview.png can never disagree about who wears what.
import costume  # noqa: E402
import moods  # noqa: E402
from sprites import COSTUMES  # noqa: E402

import physics  # noqa: E402
import play  # noqa: E402
import toy  # noqa: E402
import roam  # noqa: E402
import windows  # noqa: E402
from alerts import Alerts  # noqa: E402
from bridge import Bridge  # noqa: E402
from bubble import Board, Bubble, Panel, Tag  # noqa: E402
from vector_motion import Spring  # noqa: E402
from creature import (  # noqa: E402,F401
    BORDER_SPEED, DIZZY_KNOCKS, EDGE_MARGIN, GROUND_MARGIN, PATROL_SPEED, PUFF_SECS,
    SETTLE_SPEED, STALE_SECS, STROLL_SECS, Creature)
from crowd import Crowd  # noqa: E402,F401
import pointer  # noqa: E402,F401
from pointer import ROAM_MODES, SIZES, Pointer  # noqa: E402,F401
from readout import ALL, Readout  # noqa: E402,F401
from roster import Roster  # noqa: E402
from sessions import ROOT as SESSIONS_ROOT, SessionStore  # noqa: E402

def _unix_signal_add():
    """Whichever of the three spellings this PyGObject actually has.

        3.50+   GLibUnix.signal_add
        3.48    GLibUnix typelib is present but only carries signal_add_full
        older   no GLibUnix at all; GLib.unix_signal_add is the one that exists
                (it still works everywhere, it only warns as deprecated on 3.50+)

    Every failure mode here is an exception at *import* time, and an import that
    raises is the worst kind of failure this daemon has: notify.sh starts him
    detached, and start_log() has not redirected anything yet, so the traceback
    goes nowhere and he simply never appears. Hence: no attribute is assumed to
    exist, and the catch-all names AttributeError as well.
    """
    try:
        gi.require_version("GLibUnix", "2.0")
        from gi.repository import GLibUnix
    except (ValueError, ImportError):  # pragma: no cover - depends on the box
        return GLib.unix_signal_add
    for name in ("signal_add", "signal_add_full"):
        fn = getattr(GLibUnix, name, None)
        if fn is not None:
            return fn
    return GLib.unix_signal_add  # pragma: no cover - typelib with neither


unix_signal_add = _unix_signal_add()

HERE = Path(__file__).parent
POS = HERE / "pos.json"
TAGS = SESSIONS_ROOT / "tags.json"     # which session has which name and colour
PREFS = HERE / "prefs.json"
PIDFILE = HERE / "daemon.pid"
LOCKFILE = HERE / "daemon.lock"
LOGFILE = HERE / "guy.log"
LOG_MAX = 256 * 1024

TICK_HZ = 60          # motion updates per second
SLEEP_HZ = 10         # throttled tick rate once he is asleep
# Per-posture tick rate; anything absent runs at TICK_HZ.
#
# The body is drawn from springs now rather than stepped through baked frames,
# so there is no longer an animation fps to merely outrun - motion is continuous
# and 60Hz is what makes it look it. What has not changed is that a creature who
# is only breathing does not need 60Hz to do it, so the quiet postures stay
# throttled. That is the same reasoning the sprite version used, applied to a
# different set of numbers.
MODE_HZ = {
    "idle": 15,       # breathing
    # Drawing him is nearly the whole cost (2ms a frame against 0.1 of logic), and
    # a working day is mostly this posture. The springs are stepped by time, so
    # half the frames is the same motion.
    "working": 20,
    "patrol": 30,     # 45px a second: a step and a half a frame
    "error": 15,
    "sleep": SLEEP_HZ,
}
BUSY_HZ = 30          # standing there, but something small is moving
HIDDEN_HZ = 2         # behind a full-screen app: alerts and the check to come back
STUMBLE_HZ = 5        # after a frame that raised, until one does not
STUMBLE_LOG = 60.0    # secs between tracebacks for the same trouble
FULLSCREEN_POLL = 1.0         # secs between full-screen checks while awake
FULLSCREEN_POLL_ASLEEP = 4.0  # and while he sleeps
DEFAULT_SCALE = 4
LISTEN_AFTER = 20.0   # secs of waiting on you before the headphones go on
WINCE_SECS = 1.8      # how long a failed step shows on his face
TAG_SPACE = 12        # px of the window under the floor, for the name at his feet
DRESS_SECS = 30.0     # how long an outfit from the menu stays on
CALL_SECS = 2.5       # how long a small one waves when it has something to say
BOARD_SECS = 12.0     # and the list of them, which takes longer to read
FETCH_AFTER = 120.0   # secs a prompt waits before he walks over about it
FETCH_EVERY = 300.0   # and again, this much later
FETCH_MOST = 3        # times; after that you know
PIN_SECS = 7.0        # how long a click keeps a session's details up


def write_whole(path, text):
    """Replace a file in one step: killed half way, the old one is still there."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text)
    os.replace(tmp, path)


def primary_geometry(workarea=False):
    """Rect of the monitor he lives on, across GTK3's three monitor APIs.

    With `workarea` it is the part of that monitor panels and docks leave free,
    which is what he roams: along the edge of the top bar, not under it.

    get_primary_monitor() on Gdk.Display is 3.22+; before that the same two
    questions were asked of Gdk.Screen. A multi-head box with no primary set
    answers None to the first one, which is why get_monitor(0) is a fallback and
    not an else-branch.

    DECK_GUY_SCREEN=1920x1080 overrides it, for drawing off-screen: a display
    with nobody looking at it (run_tests.py) reports itself a few pixels wide.
    """
    forced = os.environ.get("DECK_GUY_SCREEN", "").split("x")
    if len(forced) == 2 and all(p.isdigit() for p in forced):
        return SimpleNamespace(x=0, y=0, width=int(forced[0]), height=int(forced[1]))
    display = Gdk.Display.get_default()
    monitor = None
    if display is not None:
        get_primary = getattr(display, "get_primary_monitor", None)
        if get_primary is not None:
            monitor = get_primary()
        if monitor is None and hasattr(display, "get_monitor"):
            monitor = display.get_monitor(0)
    if monitor is not None:
        if workarea and hasattr(monitor, "get_workarea"):
            return monitor.get_workarea()
        return monitor.get_geometry()

    screen = display.get_default_screen() if display else Gdk.Screen.get_default()
    idx = 0
    if hasattr(screen, "get_primary_monitor"):
        idx = max(screen.get_primary_monitor(), 0)
    return screen.get_monitor_geometry(idx)


class Deck(Pointer, Readout, Crowd, Gtk.Window):
    def __init__(self, args):
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self.args = args
        prefs0 = self._load_prefs()
        scale = args.scale or int(prefs0.get("scale", DEFAULT_SCALE))
        self.sp = vector.Sheet(scale if scale in SIZES.values() else DEFAULT_SCALE)

        self.roam = prefs0.get("roam", "border")
        if self.roam not in ROAM_MODES.values():
            self.roam = "border"
        gx, gy, self.win_w, full_h = self._placed = self._window_rect()
        self.win_h = full_h - TAG_SPACE        # all of it he can be in; names go below
        self.ground_y = self.win_h - GROUND_MARGIN

        home = self._load_home(self.win_w // 2)
        self.creature = Creature(self.sp, home, args.idle_secs, on_stale=self.on_stale)
        self.creature.roam = self.roam
        self.rig = vector.Rig()
        self._fence()
        self._restore_border_home()

        self.set_app_paintable(True)
        visual = self.get_screen().get_rgba_visual()
        if visual:
            self.set_visual(visual)
        self.set_decorated(False)
        self.set_keep_above(True)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_accept_focus(False)
        self.set_type_hint(Gdk.WindowTypeHint.DOCK)
        self.set_default_size(self.win_w, full_h)
        self.move(gx, gy)
        self.stick()

        self.add_events(
            Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.BUTTON_RELEASE_MASK
            | Gdk.EventMask.POINTER_MOTION_MASK
            | Gdk.EventMask.LEAVE_NOTIFY_MASK
        )
        self.connect("draw", self.on_draw)
        self.connect("button-press-event", self.on_press)
        self.connect("button-release-event", self.on_release)
        self.connect("motion-notify-event", self.on_motion)
        self.connect("leave-notify-event", self.on_leave)
        self.connect("destroy", lambda *_: Gtk.main_quit())
        # monitor-added/removed arrived with the monitor API in 3.22.
        display = Gdk.Display.get_default()
        if display is not None and GObject.signal_lookup("monitor-added", type(display)):
            display.connect("monitor-added", lambda *_: self._refit_soon())
            display.connect("monitor-removed", lambda *_: self._refit_soon())
        # A new resolution or scale on the *same* monitor adds and removes none.
        for name in ("size-changed", "monitors-changed"):
            self.get_screen().connect(name, lambda *_: self._refit_soon())

        self._drag = None
        self._dragged = False
        self._last_bbox = None
        self._last_readout = None
        self._last_t = time.time()
        self._demo_step = 0
        self._demo_next = time.time() + 3
        self._demo_t0 = self._demo_started = time.time()

        # The readout. Both sit above the tallest hop rather than above his head,
        # so a jump does not fling the bubble around or land him on top of it.
        self.bubble = Bubble(self.sp.scale)
        self.panel = Panel(self.sp.scale)
        self._bubble_until = 0.0
        self._hover = False
        self._quiet_hover = False     # set by a press, cleared when the pointer leaves
        self._throw = physics.Tracker()   # the drag's recent path, for a throw
        self._ball_grab = None            # pointer offset while the ball is held
        self.playmate = play.Playmate()
        self._play_x = None               # his x last tick, for how fast he moved into it
        self._play_happy_until = 0.0
        self.ball = None
        if prefs0.get("ball"):
            self.set_ball(True)
        prefs = self._load_prefs()
        # Turning the bubble off leaves the hover panel working, so the
        # information is still one hover away rather than gone.
        self.show_bubble = bool(prefs.get("bubble", True))
        self.fetch = bool(prefs.get("fetch", True))      # walk over when a prompt goes unanswered
        self._fetching = False
        self.board = Board(self.sp.scale)
        self._over_board = False
        # A short-lived line that outranks the bubble's usual contents. Only ever
        # set in answer to a deliberate gesture, so it is allowed to interrupt.
        self._say = ("", 0.0)
        # Sound ships off. It is the fastest way to turn a charming thing into
        # an annoying one, and unlike the badge you cannot ignore it.
        # No default thresholds repeated here. They were, and changing the ones
        # in alerts.py then did nothing at all to the running daemon - it kept
        # toasting at the old 60s while every test and every document said 10.
        # `Alerts` falls back on its own constants when handed None.
        self.alerts = Alerts(toast=prefs.get("toast", True),
                             sound=prefs.get("sound", False),
                             first=prefs.get("alert_secs"),
                             repeat=prefs.get("alert_repeat_secs"),
                             name=lambda sid: self.roster.name(sid))
        self._alert_key = None
        print(f"alerts: toast={self.alerts.toast} sound={self.alerts.sound} "
              f"first={self.alerts.first}s repeat={self.alerts.repeat}s", flush=True)

        self._press_btn = ""          # the avatar a button went down on
        self._react = ("", 0.0)       # (expression, until): a passing feeling
        self._felt = {}               # session id -> the last step he reacted to
        self._ended = None            # and the last turn that ended badly
        self._idling = False          # out with the mug: nothing to do but wait
        # Which session is which. News waits its turn here and names itself.
        self.roster = Roster(None if args.demo else TAGS)
        self._news = deque()          # (session id, line, colour, when)
        self._telling = None          # the one being said, and until when
        self._calls = {}              # session id -> until: a small one waving you over
        self._pin = None              # (session id or None for him, until): a click
        self._panel_sid = None        # whose details are up, when not his own
        self._bubble_sid = None       # and whose line
        self._tags = {}               # session id -> its Tag
        self._tag_rects = []          # [(session id, rect)] as last laid out
        self._last_tags = []
        self._kids_tag = Tag()        # "agent: Explore", under the helpers
        self._kids_rect = None
        self.bridge = None
        if not args.demo:
            self.bridge = Bridge(SESSIONS_ROOT / "buddy.sock", cue=self._bridge_cue,
                                 tag=lambda d: self.roster.tag(d.get("session_id"))).start()

        # Phase 4: every other live session stands beside him; the featured
        # session's subagents trail behind. One Rig each, keyed by id.
        self._avatars = {}
        self._sidekicks = {}
        self._avatar_rects = []       # [(session_id, rect)]
        self._sidekick_rects = []     # [(agent_id, rect)]
        self._more = []               # [((x, y), n)] "+n" labels
        self._hover_sid = None        # an avatar under the pointer
        self._pointer = None          # (x, y, when) of the last motion over him
        # Readouts pop in: a spring from slightly small to rest, with a touch
        # of overshoot. Keyed on which readout is up, so a new one pops and a
        # ticking timer does not.
        self._pop = Spring(1.0, k=260.0, damping=0.55)
        self._pop_key = None
        # Costume props spring onto him from nothing, with a wobble of overshoot.
        self._prop_pop = Spring(1.0, k=220.0, damping=0.42)
        self._last_costume = None
        self._last_others = []
        self._walk = {}               # id -> drawn x, easing toward its layout spot
        self._celebrated = None       # (session, ts) of the last turn he jumped for
        self._prev_featured = None
        self._leaving = []            # [rig, x, y, w, h, dir, alpha] walking off

        # No polling: notify.sh writes a file per session and the store watches
        # the directory. --demo drives him from the script below instead.
        self.store = None
        if not args.demo:
            self.store = SessionStore(on_change=self.on_sessions).start()

        self.show_all()
        self._tick_id = GLib.timeout_add(1000 // TICK_HZ, self.tick)

    # ------------------------------------------------------------------ state
    def _strip_height(self):
        """Tall enough for him, his highest hop, and the tallest readout."""
        return max(self.args.height or 0, self.sp.h + 340) + TAG_SPACE

    def _window_rect(self):
        """(x, y, w, h) of the window, in screen coordinates.

        Roaming needs the whole free area of the monitor: walls and ceiling are
        just places to draw in one window, and the bubble and panel never have
        to cross from one window into another. With roaming off he only ever
        needs the strip along the bottom, so that is all he takes.
        """
        geo = primary_geometry(workarea=True)
        if self.roam == "off":
            h = min(self._strip_height(), geo.height)
            return geo.x, geo.y + geo.height - h, geo.width, h
        return geo.x, geo.y, geo.width, geo.height

    def _place_window(self):
        """Size and move the window to `_window_rect`, and fence him inside it."""
        x, y, self.win_w, full_h = self._placed = self._window_rect()
        self.win_h = full_h - TAG_SPACE
        self.ground_y = self.win_h - GROUND_MARGIN
        self.resize(self.win_w, full_h)
        self.move(x, y)
        self._fence()
        self._last_key = None
        self.queue_draw()
        return x, y

    def set_roam(self, roam):
        """Right-click -> Roam. Remembered in prefs.json."""
        if roam == self.roam:
            return
        self._cancel_drag()
        self.creature.set_roam(roam)
        self.roam = roam
        self._place_window()
        if self.creature.border_s is None:
            self.creature.x = self.creature.clamp(self.creature.x)
        self._save_prefs()
        print(f"roam -> {roam}", flush=True)

    def set_scale(self, scale):
        """Resize him live, from the Size menu. Remembered in prefs.json."""
        if scale == self.sp.scale:
            return
        self.sp = vector.Sheet(scale)
        self.creature.sp = self.sp
        self.bubble, self.panel, self.board = Bubble(scale), Panel(scale), Board(scale)
        self._avatars.clear()
        self._sidekicks.clear()
        self._walk.clear()
        self._place_window()
        if self.creature.border_s is None:
            self.creature.x = self.creature.clamp(self.creature.x)
        if self.ball is not None:        # a new ball at the new size, dropped in again
            self.set_ball(False)
            self.set_ball(True)
        self._last_key = None
        self.queue_draw()
        self._save_prefs()
        print(f"size -> scale {scale}", flush=True)

    def _fence(self):
        """Keep his whole body on screen, however wide the strip currently is."""
        self.creature.cancel_roam_action()
        half = self.sp.w / 2
        self.creature.set_limits(half + EDGE_MARGIN, self.win_w - half - EDGE_MARGIN)
        self.creature.wrap_w = self.win_w
        self.creature.set_border(
            roam.Border(self.win_w, self.win_h, self.sp.w, self.sp.h, GROUND_MARGIN))

    def _refit_soon(self):
        """One refit for the burst of signals a layout change makes, once the
        window manager has settled the new work area."""
        if getattr(self, "_refit_id", 0):
            GLib.source_remove(self._refit_id)

        def go():
            self._refit_id = 0
            if self._window_rect() != getattr(self, "_placed", None):
                self._refit()
            return False

        self._refit_id = GLib.timeout_add(400, go)

    def _refit(self):
        """Screen layout changed - re-hug the primary monitor."""
        self._cancel_drag()
        x, y = self._place_window()
        print(f"refit to {self.win_w}x{self.win_h}+{x}+{y}", flush=True)

    def _load_home(self, default):
        try:
            x = float(json.loads(POS.read_text())["home_x"])
            return x if math.isfinite(x) else default
        except Exception:
            return default

    def _restore_border_home(self):
        if self.roam != "border":
            return
        try:
            saved = json.loads(POS.read_text())
            c = self.creature
            c.border_s = c.border.distance(saved["edge"], saved["position"])
            c.pose_on_border()
        except (OSError, ValueError, TypeError, KeyError):
            pass

    def _save_home(self):
        try:
            c = self.creature
            saved = {"home_x": int(c.home_x)}
            if self.roam == "border" and c.border_s is not None:
                saved["edge"], saved["position"] = c.border.location(c.border_s)
            write_whole(POS, json.dumps(saved))
        except OSError:
            pass

    def _load_prefs(self):
        try:
            data = json.loads(PREFS.read_text())
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save_prefs(self):
        try:
            prefs = self._load_prefs()
            for gone in ("approve", "click_focus"):      # switches he no longer has
                prefs.pop(gone, None)
            prefs.update({"bubble": self.show_bubble,
                          "toast": self.alerts.toast, "sound": self.alerts.sound,
                          "scale": self.sp.scale,
                          "roam": self.roam,
                          "fetch": self.fetch,
                          "ball": self.ball is not None})
            write_whole(PREFS, json.dumps(prefs, indent=2))
        except OSError:
            pass

    # ---------------------------------------------------------------- sessions
    def on_sessions(self, store):
        """A session file changed. Phase 1 mirrors the most recent one only.

        Called by the file monitor, not on a timer, so there is nothing to do
        here when Claude Code is quiet.
        """
        s = store.featured()
        if s is None:
            # A slump he has not acknowledged outlives the session that caused
            # it. Resetting him to idle here would erase the only evidence that
            # anything went wrong the moment the dead session got reaped - and
            # `slumped` rather than `mode == "error"` because the reap usually
            # lands during the wave, when the slump is still parked behind it.
            if not (self.creature.slumped and self.alerts.pending()):
                self.creature.set_mode("idle")
            return
        now = time.time()
        self.creature.last_activity = now
        self.alerts.clear_local()          # this session is alive after all
        if s.state == "jump":
            # Once per finished turn. The mod rewrites the session file every
            # 15s as a heartbeat and the state stays "jump" until the next
            # prompt, so reacting to the state alone celebrated on every beat.
            key = (s.id, s.ts)
            if s.mood.name == "waiting":
                self.creature.set_mode("idle")     # not over yet: see hear_heartbeat
            elif key != self._celebrated and now - s.ts < 15:
                self._celebrated = key
                self.creature.set_mode("jump", duration=s.task_secs)
            elif self.creature.mode == "working" and not self._idling:
                self.creature.set_mode("idle")     # the work he was showing is over
        elif s.state == "working":
            was = self.creature.mode
            self.creature.set_mode("working")
            if was != "working":
                self.creature.working_since = now
            self.creature.set_costume(s.outfit, now)
            self.creature.may_cook = s.mood.name == "working"
        elif s.state == "error":
            self.creature.set_mode("error")
        elif s.state == "idle":
            self.creature.set_mode("idle")
        self._feel(s, now)

    def _feel(self, s, now):
        """The moment something ends: proud of passing tests or a push, caught
        out by an interrupt. Once each; the file is rewritten every heartbeat."""
        last = s.last or {}
        at = last.get("at")
        if isinstance(at, (int, float)) and at != self._felt.get(s.id):
            self._felt[s.id] = at
            feeling = moods.reaction_to(last) if now - at < 10 else None
            if feeling:
                expression, secs, confetti = feeling
                self.react(expression, secs, now)
                self.rig.p["bob"].nudge(-14.0)
                if confetti:
                    self.rig._confetti(confetti)
        if s.ended in moods.ENDINGS and now - s.ts < 10 and self._ended != (s.id, s.ts):
            self._ended = (s.id, s.ts)
            self.react(*moods.ENDINGS[s.ended], now)

    def _bridge_cue(self, d):
        cue = d.get("cue")
        if cue not in ("wave", "jump"):
            return {"ok": False}
        GLib.idle_add(lambda: (self.creature.cue("wave") if cue == "wave"
                               else self.creature.set_mode("jump", 12), False)[1])
        return {"ok": True}

    def update_roster(self, now):
        """Who is here, and who has just finished or failed something."""
        if not self.store:
            return
        gone = [(s, self.roster.name(s.id), self.roster.colour(s.id)) for s in self.store.lost]
        self.store.lost.clear()
        for sid, words in self.roster.sync(self.store.sessions.values(), now):
            line = f"{self.roster.name(sid)}: {words}"
            print(f"news {line}", flush=True)
            self._news.append((sid, line, self.roster.colour(sid).rgb, now))
            self._calls[sid] = now + CALL_SECS
        for lost, name, colour in gone:
            self.mourn(lost, name, colour, now)
        s = self.store.featured(now)
        if s is not None:
            self._shown_name = self.roster.name(s.id)
        colour = self.roster.colour(s.id) if s is not None else None
        self.rig.scarf = colour.rgb if colour else None

    def mourn(self, s, name, colour, now):
        """A session went silent in the middle of something: its terminal was
        closed or it crashed. There is no other word of it, so he says so."""
        name = name or s.project or "a session"
        print(f"lost {name}", flush=True)
        if self.store.sessions:
            self._news.append((s.id, f"{name}: stopped answering", colour.rgb if colour else None, now))
        else:
            self.creature.set_mode("error")
            self.alerts.local("session_died", f"{name} stopped answering", now)

    def update_fetch(self, now):
        """A prompt nobody answers. The bubble has been up for two minutes and
        you have not seen it, so he goes where you look: the middle."""
        a, c = self.alerts.current(), self.creature
        if a is None or a.rank != 0:
            self._fetching = False
            return
        if c.mode in ("idle", "patrol"):
            c.last_activity = now              # not the time for a nap
        if self._fetching and c.arrived:
            self._fetching = c.arrived = False
            self.rig.jiggle.nudge(8.0)
            c.cue("wave")
        if (not self.fetch or a.fetched >= FETCH_MOST
                or a.waited(now) < FETCH_AFTER + a.fetched * FETCH_EVERY
                or c.dragging or c.airborne or c.roam_action or c.mode in ("cue", "wake")):
            return
        a.fetched += 1
        print(f"nobody has answered for {a.waited(now):.0f}s, walking over", flush=True)
        c.set_mode("idle")
        self._fetching = c.walk_to(self.win_w / 2, now)
        if not self._fetching:
            c.cue("wave")

    def show_session(self, sid):
        """From the menu: always open, never the second click that closes."""
        self._pin = None
        if sid in self.store.sessions:
            self.look_at(sid)

    def show_all_sessions(self):
        self._pin = (ALL, time.time() + BOARD_SECS)

    def see_all(self):
        """Every finished mark and every alarm, taken down at once. A prompt
        still waits, and its mark says so until you answer it."""
        for sid in list(self.store.sessions):
            self.roster.seen(sid)
        self._news.clear()
        self._telling = None
        if self.alerts.ack():
            self.creature.leave_error()
        print("all seen", flush=True)

    def look_at(self, sid):
        """You clicked a session, his own or a small one: show what it is up to,
        and take down whatever it had up for you. Clicking again puts it away."""
        now = time.time()
        shown = self.store.featured(now) if self.store else None
        his = sid is None or (shown is not None and sid == shown.id)
        about = sid or (shown.id if shown else None)
        # Clicking him with several sessions open asks about all of them.
        every = sid is None and self.store is not None and len(self.store.sessions) > 1
        pin = ALL if every else None if his else sid
        again = self._pin is not None and self._pin[0] == pin and now < self._pin[1]
        self._pin = None if again else (pin, now + (BOARD_SECS if every else PIN_SECS))
        if about and self.roster.seen(about):
            print(f"seen {self.roster.name(about)}", flush=True)
        self._news = deque(n for n in self._news if n[0] != about)
        if self._telling and self._telling[0] == about:
            self._telling = None
        if self.alerts.ack(session_id=about or ""):
            print("alert acknowledged", flush=True)
            if his:
                self.creature.leave_error()

    def on_stale(self):
        """A working session stopped answering. Say so rather than shrugging."""
        name = getattr(self, "_shown_name", "")
        self.alerts.local("session_died", f"{name or 'the session'} stopped answering")

    def on_alerts(self, now):
        """React to the alert changing. Everything else here only reads it.

        The wave is the cue, not a mode: he keeps whatever costume he had on, so
        a permission prompt in the middle of a Bash call still looks like a Bash
        call that is stuck, which is what it is.
        """
        live = self.store.live() if self.store else []
        self.alerts.update(live, now)
        a = self.alerts.current()
        key = (a.session_id, a.kind, a.since) if a else None
        if key == self._alert_key:
            return
        self._alert_key = key
        if a is None:
            return
        print(f"alert {a.kind}: {a.message}", flush=True)
        shown = self.store.featured(now) if self.store else None
        if a.session_id and shown is not None and a.session_id != shown.id:
            self._calls[a.session_id] = now + CALL_SECS      # that one's business: it waves
            return
        c = self.creature
        c.last_activity = now
        c.return_to_floor()
        if c.mode == "sleep":
            c.set_mode("idle")     # being asked a question is a reason to wake up
        if a.failed:
            # He winces. A wave is for calling you over, and it comes with a
            # grin: greeting a failed build with one read as him being pleased.
            self.react("wince", WINCE_SECS, now)
            self.rig.jiggle.nudge(8.0)
        else:
            c.cue("wave")

    def react(self, expression, secs, now=None):
        """A feeling that passes: shown over whatever his face was doing."""
        self._react = (expression, (now or time.time()) + secs)

    DEMO = [
        ("idle", 4.0), ("patrol", 6.0), ("wave", 2.0),
        ("read", 5.0), ("write", 5.0), ("shell", 5.0), ("test", 5.0), ("git", 5.0),
        ("pack", 5.0), ("build", 5.0), ("scan", 5.0), ("magic", 5.0), ("plug", 5.0),
        ("plan", 6.0), ("cook", 7.0), ("sweep", 5.0), ("wait", 7.0),
        ("listen", 6.0), ("jump", 3.0), ("alert", 5.0), ("error", 5.0),
        ("idle", 2.0), ("sleep", 4.0), ("idle", 3.0),
    ]
    DEMO_LABELS = {
        "read": "Read sessions.py", "write": "Edit src/auth.py",
        "shell": "Bash ./deploy.sh", "test": "Bash pytest -q", "git": "Bash git push",
        "pack": "Bash npm install", "build": "Bash make", "magic": "Skill code-review",
        "plug": "mcp linear", "plan": "planning", "sweep": "tidying up the context",
        "wait": "waiting on background work", "scan": "WebFetch docs.anthropic.com",
        "cook": "Task Explore the repo", "jump": "done",
    }

    def put_on_headphones(self, now):
        """Skip the wait: idle, as if nobody had needed him for LISTEN_AFTER.
        Anything that really happens next takes them off as usual."""
        self.creature.set_costume(None, now)
        self.creature.set_mode("idle")
        self.creature.last_activity = now - LISTEN_AFTER - 0.1

    def run_demo(self, now):
        if now < self._demo_next:
            return
        mode, hold = self.DEMO[self._demo_step % len(self.DEMO)]
        self._demo_step += 1
        self._demo_next = now + hold
        self.creature.last_activity = now
        self._demo_started = now
        label = self.DEMO_LABELS.get(mode, "")
        if label:
            self.bubble.set(label)
            self._bubble_until = now + hold
        if mode not in ("alert", "error"):
            self.alerts.clear_local()
        if mode == "alert":
            # A fake alert, because the real one needs a real permission prompt
            # and there is no way to stage one of those on demand.
            self.alerts.local("permission_prompt",
                              "Claude needs your permission to use Bash", now)
        elif mode == "error":
            self.alerts.local("session_failed", "Bash failed: exit 2", now)
            self.creature.set_mode("error")
        elif mode == "jump":
            # cycle the three celebration sizes so all of them get seen
            self.creature.set_mode("jump", duration=[2, 12, 45][self._demo_step % 3])
        elif mode == "patrol":
            self.creature.start_patrol(now, hold)
        elif mode == "wave":
            self.creature.cue("wave")
        elif mode == "listen":
            self.put_on_headphones(now)
        elif mode in COSTUMES:
            # `COSTUMES`, not `sp.has(mode)`: every costume is an animation but
            # not every animation is a costume, so the loose test caught `idle`
            # and `sleep` too and dressed him up as them. It looked close enough
            # to be missed - except that `sleep` never entered the sleep *mode*,
            # so the zzz trail never appeared in the demo at all.
            self.creature.set_mode("working")
            self.creature.set_costume(mode, now)
        else:
            self.creature.set_mode(mode)
        print(f"[demo] {mode}", flush=True)

    # ------------------------------------------------------------------- tick
    def tick(self):
        """One frame, and the timer for the next.

        GLib drops a timer whose callback raises, so one bad frame used to leave
        him frozen on screen for good while everything that checks on him saw a
        healthy process. A frame that fails is logged and the next one runs.
        """
        try:
            want = self._frame()
        except Exception:
            self._stumble("frame")
            want = STUMBLE_HZ
        if want != getattr(self, "_hz", TICK_HZ):
            self._hz = want
            self._tick_id = GLib.timeout_add(1000 // want, self.tick)
            return False
        return True

    def _stumble(self, where):
        """Log the exception being handled, but not sixty times a second."""
        text = traceback.format_exc()
        last, when = getattr(self, "_stumbled", ("", 0.0))
        now = time.time()
        if text != last or now - when > STUMBLE_LOG:
            self._stumbled = (text, now)
            print(f"{where} failed, carrying on:\n{text}", flush=True)

    def _frame(self):
        """Move everything on by one step and repaint what changed. Returns the
        rate the next one is wanted at."""
        now = time.time()
        dt = min(now - self._last_t, 0.2)
        self._last_t = now
        self.poll_fullscreen(now)
        if getattr(self, "_fullscreen_app", False):
            # Nobody can see him: no motion, no drawing. Alerts still count,
            # because a toast does reach you over a film.
            self.hear_heartbeat(now)
            self.update_roster(now)
            self.on_alerts(now)
            return HIDDEN_HZ

        if self.args.demo:
            self.run_demo(now)
        self.hear_heartbeat(now)
        self.update_roster(now)
        self.creature.update(dt, now)
        self.update_fetch(now)
        self.update_face(now)
        self.rig.update(dt, self.creature)
        if self.ball is not None:
            self.ball.step(self._ball_world(), dt)
            self.update_play(now, dt)
        self.update_others(dt)
        self.update_pop(dt)
        # Escalation is a clock, not an event, so it has to be looked at every
        # tick. There is no new timer: this is the one that was already running.
        self.on_alerts(now)
        self.update_tags()
        self.update_readout(now)

        # Repaint on what is actually visible, not on movement alone: he breathes and
        # blinks standing perfectly still, and the zzz trail, sparkles and the costume
        # puff all animate off the clock rather than off a frame index. Keying on this
        # means a still idle creature repaints 4 times a second, not 30.
        c = self.creature
        bbox = c.bbox(self.ground_y)
        if self._alert_key is not None:
            phase = int(now * 12)      # the badge pulses, so it needs its own clock
        elif c.mode == "sleep":
            phase = int(now * SLEEP_HZ)
        elif c.puff_until > now:
            phase = int(now * 20)
        elif c.sparkle:
            phase = int(now * 12)
        else:
            phase = 0
        # The readout carries a ticking timer, so it goes in the key too - otherwise
        # the elapsed count would only redraw when he happened to move.
        readout = (self.bubble.text, self.bubble.timer, self.bubble.dot, self.panel.key(), self.board.key(),
                   round(self.readout_alpha(now), 2), self.context_level(),
                   round(self._pop.x, 3), round(self._prop_pop.x, 3))
        rect = self.readout_rect(now)
        # The sprite body only changed when `frame` did, so the frame index was
        # a sound repaint key. A spring-driven body changes every tick, so the
        # tick counter goes in instead - except while asleep, where the rig is
        # effectively still and the old economy is worth keeping.
        self._seq = getattr(self, "_seq", 0) + 1
        moving = 0 if c.mode == "sleep" else self._seq
        others = self.other_rects()
        ball = self.ball.rect() if self.ball else None
        if self.ball and self.ball.moving:
            ball = ball + (round(self.ball.body.angle, 2), round(self.ball.squash, 3))
        tags = [(r, self._tags[sid].key()) for sid, r in self._tag_rects]
        if self._kids_rect:
            tags.append((self._kids_rect, self._kids_tag.key()))
        key = (c.anim, c.frame, c.facing, bbox, phase, readout, moving, tuple(others), ball,
               tuple(tags))
        if key != getattr(self, "_last_key", None):
            self._last_key = key
            body_pad = max(90, self.sp.scale * 16 + 40) if c.mode == "sleep" else 90
            pad = max(body_pad, getattr(self, "_last_body_pad", body_pad))
            self._last_body_pad = body_pad
            ghost = c.ghost_dx()
            bodies = [bbox] + ([(bbox[0] + ghost,) + bbox[1:]] if ghost else [])
            for b in filter(None, [*getattr(self, "_last_bodies", ()), *bodies]):
                self.queue_draw_area(b[0] - pad, b[1] - pad, b[2] + pad * 2, b[3] + pad * 2)
            self._last_bodies = bodies
            for r in filter(None, (self._last_readout, rect)):
                # padded for the pop's overshoot, which draws a little outside
                padx, pady = int(r[2] * 0.06) + 4, int(r[3] * 0.12) + 4
                self.queue_draw_area(r[0] - padx, r[1] - pady, r[2] + padx * 2, r[3] + pady + 4)
            for r in set(self._last_others) | set(others):
                self.queue_draw_area(r[0] - 30, r[1] - 16, r[2] + 60, r[3] + 20)
            for r, _key in set(self._last_tags) ^ set(tags):
                self.queue_draw_area(r[0] - 1, r[1] - 1, r[2] + 2, r[3] + 2)
            balls = [self.ball.rect(pad=6)] if self.ball else []
            for r in getattr(self, "_last_balls", []) + balls:
                # and down to the floor, where its shadow is
                self.queue_draw_area(r[0] - r[2] // 2, r[1], r[2] * 2,
                                     max(r[3], self.win_h - r[1]))
            self._last_balls = balls
            if (bbox != self._last_bbox or rect != self._last_readout
                    or others != self._last_others or tags != self._last_tags or balls != getattr(self, "_shape_balls", None)):
                self._shape_balls = balls
                self._update_input_shape(bbox, rect, others + [r for r, _key in tags])
            self._last_bbox = bbox
            self._last_readout = rect
            self._last_others = others
            self._last_tags = tags

        return self.wanted_hz(now)

    def wanted_hz(self, now):
        """Only as many frames as there is movement to show: a frame costs 2ms
        whatever is in it, and a day of him is mostly breathing."""
        c = self.creature
        if (c.dragging or c.falling or c.airborne or c.roam_action or c.dizzy
                or (self.ball and self.ball.moving)):
            return TICK_HZ
        hz = MODE_HZ.get(c.mode, TICK_HZ)
        if hz < BUSY_HZ and c.mode != "sleep" and (
                c.anim == "blink" or c.puff_until > now or now < self._react[1]
                or (self._pointer and now - self._pointer[2] < 1.5)
                or not (self._pop.settled and self._prop_pop.settled)
                or self._leaving or any(self._calls.get(s, 0) > now for s, _r in self._avatar_rects)
                or any(abs(self._walk.get(k, r[0]) - r[0]) > 1 for k, r in self._avatar_rects)
                or any(abs(self._walk.get("k:" + k, r[0]) - r[0]) > 1 for k, r in self._sidekick_rects)):
            return BUSY_HZ
        return hz

    def hear_heartbeat(self, now):
        """A long step says nothing for minutes and is not dead: the mod beats
        every 15s. A beat changes nothing on screen, so `on_sessions` never
        hears of it, and a build over 45s used to raise "the session stopped
        answering". It is read here instead, off the sessions already loaded.
        """
        if self.store:
            self.store.notice_sleep()
        s = self.store.featured(now) if self.store else None
        c = self.creature
        # The turn is over but a build, a server or an agent runs on: after the
        # jump he waits for it over a hot drink, instead of falling asleep.
        waiting = s is not None and s.mood.name == "waiting"
        if waiting and c.mode in ("idle", "patrol") and not (c.roam_action or c.dragging or c.airborne):
            c.set_mode("working")
            c.set_costume(moods.outfit_of(s), now)
            self._idling = True
        elif self._idling and not waiting:
            self._idling = False
            if c.mode == "working" and (s is None or s.state != "working"):
                c.set_mode("idle")
        elif (c.mode == "working" and not waiting and (s is None or s.state != "working")
              and now - c.last_activity > DRESS_SECS):
            c.set_mode("idle")          # dressed up from the menu: nobody has gone silent
        if s is not None and (s.state == "working" or waiting):
            grace = getattr(self.store, "_grace_until", 0.0)
            beat = now if now < grace else min(s.heartbeat, now)
            self.creature.last_activity = max(self.creature.last_activity, beat)

    def poll_fullscreen(self, now):
        """Hide while another app is full-screen: a video or a game, say.

        Asked on the main loop with no fork (see `windows.fullscreen_window`),
        once a second, every few while he sleeps. A full-screen terminal or editor
        does not count while a session is running: that is where you are working, and
        he is how you see what it is doing.
        """
        if self.args.demo or now < getattr(self, "_fullscreen_next", 0):
            return
        self._fullscreen_next = now + (FULLSCREEN_POLL_ASLEEP if self.creature.mode == "sleep"
                                       else FULLSCREEN_POLL)
        xid = windows.fullscreen_window()
        if xid is None:
            return
        active = bool(xid) and not self._where_you_work(xid)
        if active == getattr(self, "_fullscreen_app", False):
            return
        self._fullscreen_app = active
        if active:
            self._cancel_drag()
            self.creature.return_to_floor()
            self.hide()
        else:
            self.show()

    def _where_you_work(self, xid):
        """A full-screen terminal or editor, with a session running somewhere."""
        return bool(self.store and self.store.sessions) and windows.is_terminal(xid)

    def update_pop(self, dt):
        costume = self.creature.costume if self.creature.mode == "working" else None
        if costume != self._last_costume:
            if costume:
                self._prop_pop.snap(0.15)
                self._prop_pop.target = 1.0
            self._last_costume = costume
        self._prop_pop.step(dt)
        widget = self.readout_widget()
        key = None
        if widget.visible:
            key = (type(widget).__name__,
                   self._about(widget))
        if key != self._pop_key:
            if key is not None and (self._pop_key is None or key[0] != self._pop_key[0]):
                self._pop.snap(0.86)
                self._pop.target = 1.0
            self._pop_key = key
        self._pop.step(dt)

    # ------------------------------------------------------------------ face
    def update_face(self, now):
        """What his face says beyond the posture: the session's phase, a
        question waiting on you, and where your pointer is.

        Only while he is not mid-gesture: a jump, a wave or a slump already
        has a face of its own and is over in a second or two.
        """
        c = self.creature
        expression = None
        s = self.store.featured() if self.store else None
        mood = s.mood if s else None
        if c.anim in ("idle", "working", "patrol") or c.anim in COSTUMES:
            if mood:
                expression = mood.face
        elif c.anim == "error" and mood and mood.name == "limited":
            expression = mood.face             # worn out, not broken
        if (now < self._react[1] and expression not in ("worried", "asking")
                and c.mode not in ("sleep", "wake", "error")):
            expression = self._react[0]
        if expression is None:
            if c.roam_action == "peek":
                expression = "curious"
            elif c.roam_action in ("slide", "drop") or c.falling:
                expression = "surprised"
            elif c.dizzy > 0:
                expression = "dizzy"
            elif self._play_happy_until > now:
                expression = "happy"
            elif self.playmate.chasing:
                expression = "determined"
        # Nothing to do and nobody asking: headphones on until there is.
        # Sleep, a session starting work, or a prompt all take them off.
        listening = (expression is None and c.mode in ("idle", "patrol")
                     and now - c.last_activity > LISTEN_AFTER
                     and not (s and s.state == "working"))
        self.rig.listening = listening
        if listening and c.anim in ("idle", "blink", "patrol"):
            expression = "vibing"
        c.expression = expression

        face = self.rig.face
        if self._pointer and now - self._pointer[2] < 1.5:
            px, py, _ = self._pointer
            bx, by, bw, bh = c.bbox(self.ground_y)
            dx = (px - (bx + bw / 2)) / max(1.0, bw * 1.5) * c.facing
            dy = (py - (by + bh * 0.45)) / max(1.0, bh * 1.5)
            face.look(dx, dy, hold=0.3)
        elif self.ball and (self.ball.moving or self.playmate.chasing):
            # he watches it go
            bx, by, bw, bh = c.bbox(self.ground_y)
            dx = (self.ball.x - (bx + bw / 2)) / max(1.0, bw * 2.5) * c.facing
            dy = (self.ball.y - (by + bh * 0.45)) / max(1.0, bh * 2.5)
            face.look(max(-1.0, min(1.0, dx)), max(-1.0, min(1.0, dy)), hold=0.3)
        elif c.roam_action == "peek" and c.roam_phase == "hold":
            face.look(0.85, math.sin(c.trick_t * 2) * 0.35, hold=0.3)

    # ------------------------------------------------------------- the others
    def _update_input_shape(self, bbox, readout=None, others=()):
        """Only the creature and his readout catch clicks; the rest of the strip
        stays click-through. Anything drawn that is not in here is unhoverable,
        so both rectangles come from the same place the draw does."""
        if self.args.no_shape:
            return
        win = self.get_window()
        if not win:
            return
        x, y, w, h = bbox
        region = cairo.Region(cairo.RectangleInt(x, y, w, h))
        ghost = self.creature.ghost_dx()
        if ghost:
            region.union(cairo.RectangleInt(x + ghost, y, w, h))
        if readout:
            rx, ry, rw, rh = readout
            region.union(cairo.RectangleInt(rx, ry, rw, rh))
        for ox, oy, ow, oh in others:
            region.union(cairo.RectangleInt(ox, oy, ow, oh))
        if self.ball:
            region.union(cairo.RectangleInt(*self.ball.rect()))
        win.input_shape_combine_region(region, 0, 0)

    # ------------------------------------------------------------------- draw

    def _draw_body(self, cr, c, now):
        """Him, his shadow and everything that rides on him."""
        s = self.sp.scale
        x, y, w, h = c.body_bbox(self.ground_y)
        # Ground shadow: tightens as he rises, which is what sells the jump height.
        # On the border it sits under his feet in the rotated frame, so a wall or
        # the ceiling gets one too; held or falling, he is touching nothing.
        if c.mode != "sleep" and not (c.dragging or c.falling):
            tier = 0 if c.y_off < 6 else (1 if c.y_off < 26 else 2)
            key = vector.prop_key("shadow", tier)
            sw, sh = vector.prop_size(key)
            feet = self.ground_y if c.border_y is None else y + h + c.y_off
            vector.draw_prop(cr, key, c.x - sw * s / 2, feet - sh * s, s)

        # Costumes the rig draws itself ride his body; only anything left in
        # the old keyframed table is still pinned on from out here.
        specs = [] if c.anim in costume.NAMES else c.attachment_specs()
        pop = max(0.0, self._prop_pop.x)

        def prop(key, ax, ay, rot):
            if pop >= 0.999:
                vector.draw_prop(cr, key, x + ax * s, y + ay * s, s, rotate=rot)
                return
            pw, ph = vector.prop_size(key)
            cx, cy = x + (ax + pw / 2) * s, y + (ay + ph / 2) * s
            cr.save()
            cr.translate(cx, cy)
            cr.scale(pop, pop)
            cr.translate(-cx, -cy)
            vector.draw_prop(cr, key, x + ax * s, y + ay * s, s, rotate=rot)
            cr.restore()

        for key, ax, ay, z, rot in specs:
            if z == "back":
                prop(key, ax, ay, rot)
        self.rig.draw(cr, x, y, w, h, c.facing)
        for key, ax, ay, z, rot in specs:
            if z != "back":
                prop(key, ax, ay, rot)

        if c.sparkle and c.y_off > 8:
            key = vector.prop_key("sparkle", int(now * 12))
            spw = vector.prop_size(key)[0] * s
            for dx, dy in ((-spw - 6, 6), (w + 6, 18)):
                vector.draw_prop(cr, key, x + dx, y + dy, s)

        if c.puff_until > now:
            t = 1.0 - (c.puff_until - now) / PUFF_SECS
            key = vector.prop_key("puff", int(t * 3))
            pw, ph = vector.prop_size(key)
            vector.draw_prop(cr, key, x + w / 2 - pw * s / 2,
                             y - ph * s / 2, s, alpha=1.0 - t)

    def on_draw(self, _widget, cr):
        try:
            self._paint(cr)
        except Exception:
            self._stumble("drawing")
        return False

    def _paint(self, cr):
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_rgba(0, 0, 0, 0)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)

        c = self.creature
        s = self.sp.scale
        x, y, w, h = c.bbox(self.ground_y)
        now = time.time()

        # Straddling a screen edge on a stroll, he is drawn twice: the part off
        # one side shows on the other.
        ghost = c.ghost_dx()
        for dx in (0, ghost) if ghost else (0,):
            cr.save()
            cr.translate(dx, 0)
            if c.angle:
                bx, by, bw, bh = c.body_bbox(self.ground_y)
                cx, cy = bx + bw / 2, by + bh / 2
                cr.translate(cx, cy)
                cr.rotate(c.angle)
                cr.translate(-cx, -cy)
            self._draw_body(cr, c, now)
            cr.restore()

        if self.ball:
            self.ball.draw(cr, self.ground_y)
        self.draw_context_pip(cr, c)
        self.draw_alert_badge(cr, c, now)
        self.draw_others(cr, now)
        for sid, (tx, ty, _tw, _th) in self._tag_rects:
            self._tags[sid].draw(cr, 0, 0, self.win_w, origin=(tx, ty))
        if self._kids_rect:
            self._kids_tag.draw(cr, 0, 0, self.win_w, origin=self._kids_rect[:2])

        # Readout last, on top of everything. The panel replaces the bubble rather
        # than stacking under it: the bubble's line is already the panel's `step`
        # row, and stacking would need a strip half again as tall.
        pop = self._pop.x
        rect = self._readout_geometry()
        origin = rect[:2]
        widget = self.readout_widget()
        if widget is not self.bubble:
            widget.draw(cr, self.readout_cx, self.readout_y, self.win_w,
                            scale=pop, origin=origin)
        else:
            self.bubble.draw(cr, c.x, self.readout_y, self.win_w,
                             self.readout_alpha(now), scale=pop, origin=origin)

        if c.mode == "sleep":
            gw, gh = vector.prop_size("zzz")
            for zx, zy, size, alpha in roam.sleep_trail(
                    (x, y, w, h), (gw * s, gh * s), now,
                    c.hanging_sleep, (self.win_w, self.win_h)):
                cr.save()
                cr.translate(zx, zy)
                cr.scale(size, size)
                vector.draw_prop(cr, "zzz", 0, 0, s, alpha=alpha)
                cr.restore()

    # -------------------------------------------------------------- interaction
    def say(self, text, secs=3.0):
        """Put one line in the bubble now, whatever else it was showing."""
        self._say = (text, time.time() + secs)

    def set_ball(self, on):
        """Right-click -> Play -> Ball. It drops in from the top, near him."""
        if on and self.ball is None:
            x = self.creature.x + random.choice((-1, 1)) * random.uniform(150, 300)
            r = toy.RADIUS * self.sp.scale
            self.ball = toy.Ball(self.sp.scale, min(max(x, r), self.win_w - r), r + 4)
        elif not on and self.ball is not None:
            r = self.ball.rect(pad=6)
            self.queue_draw_area(r[0], r[1], r[2], self.win_h - r[1])
            self.ball = None
            self._ball_grab = None
        self._last_key = None

    def update_play(self, now, dt):
        """He and the ball bump into each other, and sometimes he goes and kicks it."""
        ball, c, s = self.ball, self.creature, self.sp.scale
        moved = (c.x - self._play_x) / dt if self._play_x is not None and dt > 0 else 0.0
        self._play_x = c.x
        if not ball.held:
            y = c.border_y if c.border_y is not None else self.ground_y - self.sp.h / 2 - c.y_off
            cx, cy, cr = play.body_circle(c.x, y, c.angle, s)
            if c.flight:
                hvx, hvy = c.flight.vx, c.flight.vy
            else:
                hvx, hvy = (moved if abs(moved) < 400 else 0.0), 0.0   # a drag is not a run
            # he can be knocked over only when he is free to be: not at work,
            # not held, not hanging on a wall
            movable = (c.flight is not None or (c.can_roam and not c.dragging and not c.airborne
                                                 and (c.border_s is None or abs(c.angle) < 0.02)))
            dvx, dvy, hit = play.collide(ball.body, cx, cy, cr, hvx, hvy, movable)
            if hit > 150:
                ball.hits += 1
                self.rig.jiggle.nudge(min(10.0, hit / 120))
            if c.flight is not None:
                c.flight.vx += dvx
                c.flight.vy += dvy
            elif math.hypot(dvx, dvy) > play.KNOCK_SPEED:
                if c.border_y is None:
                    c.border_y = self.ground_y - self.sp.h / 2
                c.border_s = None
                c.throw(dvx * 1.5, min(dvy, 0.0) - 260)    # a bump, up and away
                print(f"knocked over by the ball at {hit:.0f} px/s", flush=True)

        # Arrival first: otherwise the chase, still on, sends him walking again.
        if c.arrived:
            c.arrived = False
            if self.playmate.chasing:
                vx, vy = self.playmate.arrived(now, ball, c.x, s)
                c.facing = 1 if vx > 0 else -1
                ball.push(vx, vy)
                self.rig.drift.nudge(c.facing * 60.0)    # a lunge into the kick
                self.rig.jiggle.nudge(6.0)
                self._play_happy_until = now + 1.6
                print(f"kicked the ball at {math.hypot(vx, vy):.0f} px/s", flush=True)

        free = (c.mode in ("idle", "patrol") and not c.airborne and not c.dragging
                and c.dizzy == 0 and not c.roam_action
                and (c.border_s is None or abs(c.angle) < 0.02)
                and not self.alerts.pending())
        act = self.playmate.update(now, ball, free, c.x, s)
        if act and act[0] == "go":
            if c._target_x is None or abs(c._target_x - c.clamp(act[1])) > 1:
                c.walk_to(act[1], now)
        elif act and act[0] == "stop" and c._target_x is not None:
            c.set_mode("idle")
        elif act and act[0] == "cheer":
            c.set_mode("jump", 0)

    def _ball_world(self):
        return physics.World(0, 0, self.win_w, self.ground_y)

    def go_stroll(self):
        """Menu: a stroll now, so the wrap can be seen without waiting for one."""
        c = self.creature
        if self.roam == "off" or c.mode not in ("idle", "patrol") or c.dragging or c.falling:
            self.say("Roaming is off" if self.roam == "off" else "Busy right now", 2.0)
            return
        c.last_activity = time.time()
        secs = (c.border.length / BORDER_SPEED if self.roam == "border" and c.border
                else random.uniform(*STROLL_SECS))
        c.start_patrol(time.time(), secs, stroll=True)

    def roam_trick(self, action):
        if self.creature.start_roam_action(action, time.time()):
            self.creature.last_activity = time.time()
        else:
            self.say("Busy right now", 2.0)

def start_log():
    """Send stdout/stderr to guy.log so a crashed daemon leaves evidence."""
    try:
        if LOGFILE.exists() and LOGFILE.stat().st_size > LOG_MAX:
            LOGFILE.unlink()
        fd = os.open(LOGFILE, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        os.fchmod(fd, 0o600)           # it quotes commands; nobody else's business
        os.dup2(fd, 1)
        os.dup2(fd, 2)
        os.close(fd)
        print(f"--- started {time.strftime('%Y-%m-%d %H:%M:%S')} pid {os.getpid()}",
              flush=True)
    except OSError:
        pass


def install_quit_signals():
    """Quit cleanly on INT/TERM/HUP, on whichever binding this machine has.

    GLib's own handlers, not signal.signal(): Python defers its handlers until it
    regains control from Gtk.main(), which in practice never delivers them here -
    so the plain-signal route is the last resort, not the first choice.

    The three-argument form is what every version documents, but signal_add_full
    is the C function with the user_data/destroy pair still on it, and some
    bindings expose that arity, so a TypeError here means "right function, wrong
    shape" and is worth one retry rather than a dead daemon.
    """
    quit_cb = lambda *_: (Gtk.main_quit(), False)[1]  # noqa: E731
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        for attempt in (
            lambda s: unix_signal_add(GLib.PRIORITY_HIGH, s, quit_cb),
            lambda s: unix_signal_add(GLib.PRIORITY_HIGH, s, quit_cb, None),
            lambda s: GLib.unix_signal_add(GLib.PRIORITY_HIGH, s, quit_cb),
        ):
            try:
                attempt(sig)
                break
            except (TypeError, AttributeError):
                continue
        else:
            signal.signal(sig, lambda *_: Gtk.main_quit())
            print(f"warn: GLib signal handler unavailable, using signal.signal for {sig}",
                  flush=True)


def is_buddy(pid):
    """Is this pid one of him? After a crash or a reboot the number in
    daemon.pid can belong to anything at all."""
    try:
        args = Path(f"/proc/{int(pid)}/cmdline").read_bytes().split(b"\0")
    except (OSError, ValueError):
        return False
    return any(a == b"guy.py" or a.endswith(b"/guy.py") for a in args)


_lock = None           # held open for as long as he lives; the kernel lets go for him


def single_instance():
    """One of him per folder. The lock decides, so two sessions starting in the
    same second cannot both win; the pidfile is for the scripts, and for a copy
    from before there was a lock."""
    global _lock
    try:
        _lock = open(LOCKFILE, "w")
        fcntl.flock(_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("already running", file=sys.stderr)
        return False
    except OSError:
        pass                           # a folder without locks: the pid will do
    try:
        old = int(PIDFILE.read_text())
    except (OSError, ValueError):
        old = 0
    if old and old != os.getpid() and is_buddy(old):
        print(f"already running as pid {old}", file=sys.stderr)
        return False
    PIDFILE.write_text(str(os.getpid()))
    return True


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--demo", action="store_true", help="cycle every state, ignore hooks")
    # 4 since the face got expressions: at 3 a mouth is under two pixels thick
    # and every mood reads as the same blank stare.
    p.add_argument("--scale", type=int, default=None,
                   help="pixel size (default: the Size menu's choice, else 4)")
    # 400 is the sum of the parts at scale 3: body (96), the tallest hop (46), the
    # gap above his head (10), and the hover panel that replaces the bubble (198
    # at the ten rows phase 2 brought), plus slack. Everything above him is
    # transparent and click-through, so spare height costs nothing but window
    # size, and the panel clamps if it ever wants more than there is.
    p.add_argument("--height", type=int, default=None,
                   help="strip height in px (default: fits his size)")
    p.add_argument("--idle-secs", type=int, default=300, help="seconds before he sleeps")
    p.add_argument("--no-shape", action="store_true", help="debug: skip click-through")
    p.add_argument("--no-log", action="store_true", help="keep output on the terminal")
    args = p.parse_args()

    if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
        print("no display, not starting", file=sys.stderr)
        return 1
    if not single_instance():
        return 1
    if not args.no_log and not args.demo:
        start_log()

    install_quit_signals()
    deck = Deck(args)
    Gtk.main()
    if deck.bridge is not None:
        deck.bridge.stop()
    PIDFILE.unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
