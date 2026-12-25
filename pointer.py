"""Clicks, drags, throws, and the right-click menu.

Mixed into guy.Deck. Where a press lands decides what it means, in this order:
the ball, another session's avatar, then him.
"""

import math
import time

from gi.repository import Gtk

import layout
import roam
from sessions import ROOT as SESSIONS_ROOT
from sprites import COSTUMES
from creature import EDGE_MARGIN, GROUND_MARGIN

SIZES = {"Small": 3, "Medium": 4, "Large": 5, "Huge": 6}   # right-click -> Size
MENU_SESSIONS = 8       # in the right-click menu; the list has them all
TRICKS = {"peek": "Peek round the edge", "slide": "Slide down the wall", "drop": "Drop from the ceiling"}
OUTFITS = {
    "read": "Reading", "write": "Writing", "shell": "Shell", "test": "Running tests",
    "git": "Git", "pack": "Installing", "build": "Building", "scan": "Searching the web",
    "magic": "Skill", "plug": "MCP tool", "plan": "Planning", "cook": "Agents at work",
    "sweep": "Tidying up", "wait": "Waiting",
}
ROAM_MODES = {"Off": "off", "Along the bottom": "floor", "Whole border": "border"}
THROW_MIN = 300      # px/s of pointer speed at release that counts as a throw


class Pointer:
    def _avatar_at(self, x, y):
        """Whose small one is here? The name under it counts as it."""
        small = [sid for sid, _r in self._avatar_rects]
        spots = [(sid, self.drawn_rect(sid, r)) for sid, r in self._avatar_rects]
        spots += [(sid, r) for sid, r in self._tag_rects if sid in small]
        i = layout.hit([r for _sid, r in spots], x, y)
        return spots[i][0] if i >= 0 else None

    def _cancel_drag(self):
        """A disappearing/resized overlay must not leave him held forever,
        nor the ball."""
        if self._ball_grab:
            self._ball_grab = None
            self.ball.throw(0.0, 0.0)
        if self.creature.dragging:
            self.creature.dragging = False
            self._drag = None
            self.creature.return_to_floor()

    def _on_board(self, x, y):
        """Is the pointer on the list of sessions? Lights up the line it is on."""
        self._over_board, self.board.over = False, None
        if not self.board.visible:
            return False
        bx, by, bw, bh = self._readout_geometry(self.board)
        if bx <= x < bx + bw and by <= y < by + bh:
            self._over_board, self.board.over = True, self.board.row_at(y - by)
        return self._over_board

    def on_press(self, _w, ev):
        if ev.button == 1 and self.ball and self.ball.contains(ev.x, ev.y):
            self._ball_grab = (self.ball.x - ev.x, self.ball.y - ev.y)
            self._throw.clear()
            self._throw.add(time.time(), self.ball.x, self.ball.y)
            self.ball.hold(self.ball.x, self.ball.y)
            return True
        if ev.button == 1 and self._on_board(ev.x, ev.y):
            self._press_btn = "row:" + (self.board.over or "")
            return True
        if ev.button == 1 and self._avatar_at(ev.x, ev.y):
            self._press_btn = "avatar:" + self._avatar_at(ev.x, ev.y)
            return True
        if ev.button == 1:
            # A click or a drag is not a request to read about him: the hover
            # panel stays down until the pointer has left him and come back.
            self._quiet_hover = True
            self._throw.clear()
            c = self.creature
            _bx, by, _bw, bh = c.body_bbox(self.ground_y)
            self._drag = (ev.x_root, getattr(ev, "y_root", 0.0), c.x, by + bh / 2)
            self._dragged = False
            self.creature.last_activity = time.time()
            if self.creature.mode == "sleep":
                self.creature.set_mode("idle")
        elif ev.button == 3:
            self.menu(ev)
        return True

    def on_motion(self, _w, ev):
        if self._ball_grab:
            gx, gy = self._ball_grab
            r = self.ball.r
            x = min(max(ev.x + gx, r), self.win_w - r)
            y = min(max(ev.y + gy, r), self.ground_y - r)
            self.ball.hold(x, y)
            self._throw.add(time.time(), x, y)
            return True
        if self._drag:
            root_x, root_y, start_x, start_y = self._drag
            dx, dy = ev.x_root - root_x, getattr(ev, "y_root", root_y) - root_y
            if math.hypot(dx, dy) <= 3 and not self._dragged:
                return True
            self._dragged = True
            self._pin = None               # moving him is not reading about him
            c = self.creature
            c.grab(free=self.roam == "border")
            if self.roam == "border":
                hx, hy = c.rotated_half()
                c.x = max(hx + EDGE_MARGIN, min(self.win_w - hx - EDGE_MARGIN, start_x + dx))
                c.border_y = max(hy + GROUND_MARGIN,
                                 min(self.win_h - hy - GROUND_MARGIN, start_y + dy))
                self._throw.add(time.time(), c.x, c.border_y)
            else:
                c.x = c.clamp(start_x + dx)
            c.home_x = c.clamp(c.x)
            return True
        # Motion only reaches us inside the input shape, so being here at all means
        # the pointer is on him, the readout, or another session's avatar.
        self._pointer = (ev.x, ev.y, time.time())
        if self._on_board(ev.x, ev.y):
            self._hover, self._hover_sid = False, None
            return True
        self._hover_sid = self._avatar_at(ev.x, ev.y)
        on_ball = bool(self.ball and self.ball.contains(ev.x, ev.y))
        self._hover = self._hover_sid is None and not on_ball
        return True

    def on_leave(self, _w, _ev):
        if self._drag is None:
            self._quiet_hover = False
        self._hover = False
        self._hover_sid = None
        self._over_board, self.board.over = False, None
        return True

    def on_release(self, _w, ev):
        if self._ball_grab:
            self._ball_grab = None
            vx, vy = self._throw.velocity(time.time())
            self.ball.throw(vx, vy)        # a still pointer lets go of a still ball
            return True
        pressed, self._press_btn = self._press_btn, ""
        if pressed.startswith("row:"):
            sid = pressed.split(":", 1)[1]
            if self._on_board(ev.x, ev.y) and sid and self.board.over == sid:
                self.look_at(sid)
            return True
        if pressed.startswith("avatar:"):
            sid = pressed.split(":", 1)[1]
            if self._avatar_at(ev.x, ev.y) == sid and self.store:
                if sid in self.store.sessions:
                    self.look_at(sid)
            return True
        if self._drag:
            dragged, self._drag = self._dragged, None
            if dragged:
                c = self.creature
                c.dragging = False
                if self.roam == "border":
                    vx, vy = self._throw.velocity(time.time())
                    if math.hypot(vx, vy) > THROW_MIN:
                        c.throw(vx, vy)
                        print(f"thrown at {math.hypot(vx, vy):.0f} px/s", flush=True)
                    else:
                        # near an edge he grabs hold of it; out in the open he drops
                        c.release(stick=self.sp.h)
                self._save_home()
                if (not c.can_roam
                        or self.alerts.pending()):
                    c.return_to_floor()
            else:
                self.look_at(None)
                self.creature.cue("wave")
        return True

    def on_toggle_bubble(self, item):
        self.show_bubble = item.get_active()
        if not self.show_bubble:           # a step half said; news says itself again
            self.bubble.set("")
            self._bubble_until = 0.0
        self._save_prefs()
        print(f"speech bubble {'on' if self.show_bubble else 'off'}", flush=True)

    def on_toggle_sound(self, item):
        self.alerts.sound = item.get_active()
        self._save_prefs()
        print(f"alert sound {'on' if self.alerts.sound else 'off'}", flush=True)

    def on_toggle_fetch(self, item):
        self.fetch = item.get_active()
        self._save_prefs()
        print(f"fetching {'on' if self.fetch else 'off'}", flush=True)

    def on_toggle_toast(self, item):
        self.alerts.toast = item.get_active()
        self._save_prefs()
        print(f"desktop toasts {'on' if self.alerts.toast else 'off'}", flush=True)

    def on_quit(self, _item):
        """Quit, and stay quit for this sitting.

        `notify.sh --ensure` now runs on every prompt so a daemon that died
        comes back by itself, which would otherwise make this menu item mean
        "go away for thirty seconds". The marker says a person asked. Running
        `./notify.sh --ensure idle` by hand removes it, and so does opening
        Claude Code again - a fresh launch is a person asking too, where a
        prompt in the session you quit from is not.
        """
        try:
            SESSIONS_ROOT.mkdir(parents=True, exist_ok=True)
            (SESSIONS_ROOT / "off").touch()
        except OSError:
            pass
        print("quit by menu; --ensure will leave him alone until asked", flush=True)
        Gtk.main_quit()

    def menu(self, ev):
        """Right-click. What you came for first, the sessions; then what you set
        once; then the toys; and Quit on its own at the bottom."""
        m = Gtk.Menu()
        if self._menu_sessions(m):
            m.append(Gtk.SeparatorMenuItem())
        self._submenu(m, "Notify me", [
            self._check("Desktop notifications", self.alerts.toast, self.on_toggle_toast),
            self._check("Sound", self.alerts.sound, self.on_toggle_sound),
            self._check("Walk over if I miss a prompt", self.fetch, self.on_toggle_fetch),
            self._check("Speech bubble for every step", self.show_bubble, self.on_toggle_bubble),
        ])
        self._submenu(m, "Size", self._radios(SIZES, self.sp.scale, self.set_scale))
        self._submenu(m, "Roam", self._radios(ROAM_MODES, self.roam, self.set_roam))
        play = [
            self._item("Wave", lambda: self.creature.cue("wave")),
            self._item("Jump", lambda: self.creature.set_mode("jump", 45)),
            self._item("Nap", lambda: self.creature.set_mode("sleep")),
            self._item("Headphones on", lambda: self.put_on_headphones(time.time())),
            self._item("Go for a stroll", self.go_stroll),
        ]
        play += [self._item(TRICKS[action], lambda a=action: self.roam_trick(a))
                 for action in self.creature.available_tricks()]
        play += [
            Gtk.SeparatorMenuItem(),
            self._check("Ball", self.ball is not None,
                        lambda it: (self.set_ball(it.get_active()), self._save_prefs())),
        ]
        toys = self._submenu(m, "Play", play)
        self._submenu(toys, "Dress up", [
            self._item(OUTFITS.get(name, name.capitalize()), lambda n=name: self.dress(n))
            for name in COSTUMES])
        m.append(Gtk.SeparatorMenuItem())
        m.append(self._item("Quit", lambda: self.on_quit(None)))
        m.show_all()
        # popup_at_pointer is 3.22+; the deprecated popup() is what older GTK3 has.
        if hasattr(m, "popup_at_pointer"):
            m.popup_at_pointer(ev)
        else:  # pragma: no cover - GTK < 3.22
            m.popup(None, None, None, None, ev.button, ev.time)

    def _menu_sessions(self, m):
        """A line per session, in the list's order. Returns how many."""
        rows = self.board_rows(time.time())[0] if self.store else []
        for sid, _rgb, name, _mark, (doing, *_figures) in rows[:MENU_SESSIONS]:
            m.append(self._item(f"{self.roster.colour(sid).dot} {name}: {doing}",
                                lambda i=sid: self.show_session(i)))
        if len(rows) > 1:
            m.append(self._item("Show all sessions", self.show_all_sessions))
        if any(mark for _sid, _rgb, _name, mark, _texts in rows):
            m.append(self._item("Mark all as seen", self.see_all))
        return len(rows)

    @staticmethod
    def _item(label, fn):
        item = Gtk.MenuItem(label=label)       # no mnemonics: a name may hold a "_"
        item.connect("activate", lambda _i: fn())
        return item

    @staticmethod
    def _check(label, on, fn):
        item = Gtk.CheckMenuItem(label=label)
        item.set_active(on)
        item.connect("toggled", fn)
        return item

    @staticmethod
    def _radios(choices, now, fn):
        items = []
        for label, value in choices.items():
            item = Gtk.RadioMenuItem.new_with_label_from_widget(items[0] if items else None, label)
            item.set_active(value == now)
            items.append(item)
        for item, value in zip(items, choices.values()):      # once all are set, or it fires now
            item.connect("toggled", lambda it, v=value: it.get_active() and fn(v))
        return items

    @staticmethod
    def _submenu(m, label, items):
        item, sub = Gtk.MenuItem(label=label), Gtk.Menu()
        for i in items:
            sub.append(i)
        item.set_submenu(sub)
        m.append(item)
        return sub

    def dress(self, name):
        self.creature.last_activity = time.time()
        self.creature.set_mode("working")
        self.creature.set_costume(name)
