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

    def on_press(self, _w, ev):
        if ev.button == 1 and self.ball and self.ball.contains(ev.x, ev.y):
            self._ball_grab = (self.ball.x - ev.x, self.ball.y - ev.y)
            self._throw.clear()
            self._throw.add(time.time(), self.ball.x, self.ball.y)
            self.ball.hold(self.ball.x, self.ball.y)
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
        self._hover_sid = self._avatar_at(ev.x, ev.y)
        on_ball = bool(self.ball and self.ball.contains(ev.x, ev.y))
        self._hover = self._hover_sid is None and not on_ball
        return True

    def on_leave(self, _w, _ev):
        if self._drag is None:
            self._quiet_hover = False
        self._hover = False
        self._hover_sid = None
        return True

    def on_release(self, _w, ev):
        if self._ball_grab:
            self._ball_grab = None
            vx, vy = self._throw.velocity(time.time())
            self.ball.throw(vx, vy)        # a still pointer lets go of a still ball
            return True
        pressed, self._press_btn = self._press_btn, ""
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
        m = Gtk.Menu()
        toggle = Gtk.CheckMenuItem(label="Speech bubble for every step")
        toggle.set_active(self.show_bubble)
        toggle.connect("toggled", self.on_toggle_bubble)
        m.append(toggle)
        toast = Gtk.CheckMenuItem(label="Desktop notifications")
        toast.set_active(self.alerts.toast)
        toast.connect("toggled", self.on_toggle_toast)
        m.append(toast)
        sound = Gtk.CheckMenuItem(label="Alert sound")
        sound.set_active(self.alerts.sound)
        sound.connect("toggled", self.on_toggle_sound)
        m.append(sound)

        size_item = Gtk.MenuItem(label="Size")
        sizes = Gtk.Menu()
        group = None
        for label, scale in SIZES.items():
            item = Gtk.RadioMenuItem.new_with_label_from_widget(group, label)
            group = item
            item.set_active(scale == self.sp.scale)
            item.connect("toggled", lambda it, sc=scale: it.get_active() and self.set_scale(sc))
            sizes.append(item)
        size_item.set_submenu(sizes)
        m.append(size_item)
        roam_item = Gtk.MenuItem(label="Roam")
        roams = Gtk.Menu()
        group = None
        for label, roam in ROAM_MODES.items():
            item = Gtk.RadioMenuItem.new_with_label_from_widget(group, label)
            group = item
            item.set_active(roam == self.roam)
            item.connect("toggled", lambda it, r=roam: it.get_active() and self.set_roam(r))
            roams.append(item)
        roam_item.set_submenu(roams)
        m.append(roam_item)
        toys_item = Gtk.MenuItem(label="Toys")
        toys = Gtk.Menu()
        ball = Gtk.CheckMenuItem(label="Ball")
        ball.set_active(self.ball is not None)
        ball.connect("toggled", lambda it: (self.set_ball(it.get_active()), self._save_prefs()))
        toys.append(ball)
        toys_item.set_submenu(toys)
        m.append(toys_item)
        m.append(Gtk.SeparatorMenuItem())

        items = [
            ("Wave", lambda *_: self.creature.cue("wave")),
            ("Jump!", lambda *_: self.creature.set_mode("jump", 45)),
            ("Nap now", lambda *_: self.creature.set_mode("sleep")),
            ("Headphones on", lambda *_: self.put_on_headphones(time.time())),
            ("Go for a stroll", lambda *_: self.go_stroll()),
        ]
        labels = {"peek": "Peek at edge", "slide": "Slide down wall", "drop": "Drop from ceiling"}
        items += [(labels[action], lambda *_args, a=action: self.roam_trick(a))
                  for action in self.creature.available_tricks()]
        items += [
            (f"Costume: {name}", lambda _i, n=name: (
                self.creature.set_mode("working"), self.creature.set_costume(n)))
            for name in COSTUMES
        ]
        items.append(("Quit", self.on_quit))
        for label, fn in items:
            item = Gtk.MenuItem(label=label)
            item.connect("activate", fn)
            m.append(item)
        m.show_all()
        # popup_at_pointer is 3.22+; the deprecated popup() is what older GTK3 has.
        if hasattr(m, "popup_at_pointer"):
            m.popup_at_pointer(ev)
        else:  # pragma: no cover - GTK < 3.22
            m.popup(None, None, None, None, ev.button, ev.time)
