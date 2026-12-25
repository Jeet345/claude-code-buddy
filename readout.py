"""Everything that tells you something in words or numbers, and where it goes:
the bubble, the hover panel, the context pip, the alert badge.

Mixed into guy.Deck. The widgets themselves are in bubble.py.
"""

import math

import prices
import roam
import roster
import vector
from bubble import HIGH, WARN, Meter, bar_colour
from sessions import clock, elide, job_name

BUBBLE_GAP = 10       # px between the top of his head and the bubble's tail
BUBBLE_LINGER = 2.5   # secs the last step stays readable after it ends
ALL = "*"             # pinned: not one session's details but the list of them
JOBS_SHOWN = 4        # background jobs listed in the details
NEWS_SECS = 5.0       # how long one piece of news stays up
NEWS_LATE = 60.0      # secs after which it is not worth saying any more
BUBBLE_FADE = 0.6     # secs it takes to fade out after that


class Readout:
    @property
    def readout_y(self):
        """Bottom of the upright readout, using the same placement as drawing."""
        _x, y, _w, h = self._readout_geometry()
        return y + h

    def update_readout(self, now):
        """Text and fade for the bubble, and the rows behind the hover panel.

        The bubble is deliberately quiet: it appears while a step is running and
        fades a couple of seconds after it ends, so an idle desktop has nothing
        on it but him.
        """
        featured = self.store.featured() if self.store else None
        live = self.store.sessions if self.store else {}
        if self._pin:
            about, until = self._pin
            if about == ALL and self._over_board:
                until = now + 1.0                  # you are reading it
            if now >= until or (about == ALL and not live) or (about and about != ALL and about not in live):
                self._pin = None
        all_up = self._pin is not None and self._pin[0] == ALL
        self.board.set(*self.board_rows(now) if all_up else ([],))
        if not all_up:
            self._over_board = False
        # Whose details: the one under the pointer, else the one you clicked.
        self._panel_sid = self._hover_sid or (self._pin[0] if self._pin and not all_up else None)
        hovered = self.store.sessions.get(self._panel_sid) if (self.store and self._panel_sid) else None
        s = hovered or featured
        alert = self.alerts.current()
        # Off, the bubble still speaks when one of them needs you, finishes or
        # breaks. What it no longer does is read every step out.
        words, sid = "", None
        if alert:
            sid = alert.session_id or None
            words = alert.message if self.show_bubble else roster.alert_words(alert.kind, alert.message)
            name = self.roster.name(sid) if sid else ""
            words = f"{name}: {words}" if words and name else words
        say, say_until = self._say
        news = None if words else self._next_news(now)
        if self.show_bubble and say and now < say_until:
            # Above the alert: what your own click did outranks a message you
            # have already read.
            self._put(say)
            self._bubble_until = say_until
        elif words:
            # An alert holds the bubble open for as long as it lasts. This is
            # the one thing here that is not allowed to fade out politely: the
            # whole feature is that you notice it from the other side of the
            # room while you are doing something else.
            self._put(words, clock(alert.waited(now)), sid)
            self._bubble_until = now + BUBBLE_LINGER
        elif news:
            self._put(news[1], "", news[0], news[2])
            self._bubble_until = now + BUBBLE_LINGER / 2
        elif self.show_bubble and featured and featured.state == "working" and featured.label:
            self._put(featured.label, clock(featured.elapsed(now)), featured.id)
            self._bubble_until = now + BUBBLE_LINGER

        if now > self._bubble_until + BUBBLE_FADE:
            self.bubble.set("")

        pinned = self._pin is not None and not all_up and not self._hover_sid
        if not (pinned or hovered or self._hover) or (self._quiet_hover and not pinned):
            self.panel.set([])
        elif s:
            rows = [("session", self.roster.name(s.id) or s.project or "-"),
                    ("open for", clock(s.runtime(now))),
                    ("step", s.label or "idle"),
                    ("elapsed", clock(s.elapsed(now)))]
            if s.permission_mode:
                rows.insert(1, ("mode", s.permission_mode))
            if s.agents:
                first = s.agents[0]
                what = first.get("description") or first.get("type") or "subagent"
                rows.append(("subagents", elide(f"{len(s.agents)} · {what}", 40)))
            for job in s.jobs[:JOBS_SHOWN]:
                since = job.get("since")
                took = clock(now - since) if isinstance(since, (int, float)) else ""
                rows.append(("background", f"{job_name(job)}  {took}".strip()))
            if len(s.jobs) > JOBS_SHOWN:
                rows.append(("", f"and {len(s.jobs) - JOBS_SHOWN} more"))
            if len(self.store.sessions) > 1:
                rows.append(("sessions", f"{len(self.store.sessions)} live"))
            mine = self.alerts.of(s.id) if s is featured else self._own_alert(s)
            self.panel.set(rows + self.alert_rows(mine, now) + self.metric_rows(s.metrics))
        elif self.args.demo:
            self.panel.set([("project", "deck-guy"), ("mode", "demo"),
                            ("session", clock(now - self._demo_t0)),
                            ("step", self.bubble.text or "idle"),
                            ("elapsed", clock(now - self._demo_started))]
                           + self.alert_rows(alert, now)
                           + self.demo_metric_rows(now))
        else:
            self.panel.set([("project", "-"), ("step", "no session"),
                            ("elapsed", "-")])

    def board_rows(self, now):
        """A line for every session, the ones that need you on top, and how much
        of each limit is gone."""
        rows = []
        ranked = sorted(self.store.sessions.values(),
                        key=lambda s: (-s.priority if s.priority > 2 else -1 if self.roster.unseen(s.id)
                                       else 0 if s.priority == 2 else 1, -s.ts))
        for s in ranked:
            colour = self.roster.colour(s.id)
            if colour is None:
                continue
            mark, since = self.mark_of(s), s.ts
            if mark in ("wait", "fail"):
                doing = roster.alert_words(s.alert, s.alert_msg) or "a step failed"
                a = next((a for a in self.alerts.live.values() if a.session_id == s.id), None)
                since = a.since if a else s.ts
            elif s.state == "working":
                doing, since = s.label or "working", s.prompt_ts
            elif s.mood.name == "waiting":
                doing = s.mood.label
                if s.jobs:
                    doing, since = "background: " + job_name(s.jobs[0]), s.jobs[0].get("since")
                    since = since if isinstance(since, (int, float)) else s.ts
            else:
                doing = "done, not seen" if mark else "idle"
                if s.jobs:
                    doing += f", {len(s.jobs)} in background"
            m = s.metrics
            known = m is not None and m.ok
            rows.append((s.id, colour.rgb, self.roster.name(s.id), mark,
                         (elide(doing, 40), roster.ago(now - since),
                          f"{m.fill * 100:.0f}%" if known and m.context else "-",
                          prices.money(m.cost) if known else "-")))
        lims = roster.limits(self.store.sessions.values(), now)
        foot = []
        for lim in lims[:4]:
            several = sum(o.kind == lim.kind for o in lims) > 1      # two accounts: say whose
            whose = f"  ({elide(', '.join(self.roster.name(i) for i in lim.sids), 40)})" if several else ""
            foot.append(lim.words(now) + whose)
        return rows, foot

    def _own_alert(self, s):
        a = self.alerts.of(s.id)
        return a if a is not None and a.session_id else None

    def _put(self, text, timer="", sid=None, rgb=None):
        """One line in the bubble, over whoever it is about."""
        colour = self.roster.colour(sid) if sid else None
        self._bubble_sid = sid
        self.bubble.set(text, timer, rgb or (colour.rgb if colour else None))

    def _next_news(self, now):
        """What to say next, one at a time and never late."""
        if self._telling and now < self._telling[3]:
            return self._telling
        self._telling = None
        while self._news and not self._telling:
            sid, line, rgb, when = self._news.popleft()
            if now - when < NEWS_LATE:
                self._telling = (sid, line, rgb, now + NEWS_SECS)
        return self._telling

    def alert_rows(self, alert, now):
        """One row, and only when there is something to say. A permanent
        `attention: none` row would be four more pixels of nothing on every
        hover, and would train you to stop reading the panel."""
        rows = []
        if alert:
            label = "failed" if alert.failed else "waiting"
            rows.append((label, f"{alert.message}  ({clock(alert.waited(now))})"))
        return rows

    @staticmethod
    def metric_rows(m):
        """The phase 2 half of the panel, or a single honest line saying why not.

        Every number here is greyed out the moment we are not sure of it: an
        approximate context window, a price table older than 90 days. A figure
        drawn in the same black as a known one is a figure someone will quote.
        """
        if m is None:
            return [("context", "-")]
        if not m.ok:
            return [("context", "reading transcript…", True)]

        pct = f"{m.fill * 100:.0f}%"
        approx = "~" if m.window_approx else ""
        if getattr(m, "live", False):
            # Measured by the engine: exact window, Claude Code's own cost.
            rows = [("context", f"{pct}  {prices.tokens(m.context)} / "
                                f"{approx}{prices.tokens(m.window)}", m.window_approx),
                    Meter(m.fill, dim=m.window_approx),
                    ("cost", prices.money(m.cost)),
                    ("model", f"{m.model or 'unknown'} {m.effort}".strip(), not m.model)]
            return rows
        burn = f"{prices.tokens(m.input)} in · {prices.tokens(m.output)} out"
        rows = [("context", f"{pct}  {prices.tokens(m.context)} / "
                            f"{approx}{prices.tokens(m.window)}", m.window_approx),
                Meter(m.fill, dim=m.window_approx),
                ("tokens", burn + (" (partial)" if m.partial else "")),
                ("cost", prices.money(m.cost), prices.stale() or not prices.known(m.model))]
        model = m.model or "unknown"
        rows.append(("model", f"{model} {m.effort}".strip()
                     + ("  fast" if m.speed == "fast" else ""), not m.model))
        return rows

    def context_level(self):
        """`0` fine, `1` amber, `2` red - the one number allowed out of the panel.

        Everything else in phase 2 stays behind a hover. This does not, because
        by the time you think to check, a compaction has already happened.
        """
        s = self.store.featured() if self.store else None
        m = getattr(s, "metrics", None) if s else None
        if m is None or not m.ok or m.window_approx:
            return 0            # never alarm on a number we are guessing at
        return 2 if m.fill >= HIGH else 1 if m.fill >= WARN else 0

    def draw_context_pip(self, cr, c):
        """A small badge at his shoulder. Deliberately not a costume: a costume
        says what he is doing, and this is a warning about the session."""
        level = self.context_level()
        if not level:
            return
        px = self.sp.scale
        # His sheet cell is 120x96 but the body inside it is 90x63, and `bbox`
        # returns the cell. Anchoring to the cell put the badge 33px above his
        # head in empty sky, looking like an unrelated notification - the same
        # mistake the bubble made in phase 1. Find the actual pixels instead.
        bx, by, bw, _ = c.bbox(self.ground_y)
        pad_top, _, pad_right = vector.body_inset(self.sp.scale)
        x = int(bx + bw - pad_right - px * 2)
        y = int(by + pad_top)
        cr.set_source_rgb(0.16, 0.11, 0.09)
        cr.rectangle(x - px, y - px, px * 4, px * 4)
        cr.fill()
        cr.set_source_rgb(*bar_colour(1.0 if level == 2 else WARN))
        cr.rectangle(x, y, px * 2, px * 2)
        cr.fill()

    def draw_alert_badge(self, cr, c, now):
        """The `!` on his left shoulder. The context pip has the right one.

        Two badges, two meanings, two corners: context is a slow number you
        watch, an alert is a thing that just happened. Sharing a corner would
        make them look like two states of one indicator.
        """
        s = self.store.featured() if self.store else None
        a = self.alerts.of(s.id) if s is not None else self.alerts.current()
        if a is None:
            return
        key = vector.prop_key("alert", a.frame)
        asks = a.kind == "elicitation_dialog"     # a question is not a warning
        aw, ah = vector.prop_size(key)
        s = self.sp.scale
        bx, by, _, _ = c.bbox(self.ground_y)
        pad_top, pad_left, _ = vector.body_inset(self.sp.scale)
        x = int(bx + pad_left - aw * s * 0.45)
        y = int(by + pad_top - ah * s * 0.3)
        # A slow pulse while it is unanswered. Not a flash: this can sit there
        # for twenty minutes, and anything faster than this is unliveable.
        alpha = 0.72 + 0.28 * (0.5 + 0.5 * math.sin(now * 2.4))
        if asks:
            vector.draw_question(cr, x, y, aw * s, ah * s, alpha)
        else:
            vector.draw_prop(cr, key, x, y, s, alpha=alpha)

    def demo_metric_rows(self, now):
        """--demo has no transcript, so fake a bar that sweeps the thresholds.

        Without this there is no way to eyeball the amber and red states short
        of burning a real session down to its last tokens.
        """
        fill = (now / 12.0) % 1.0
        return [("context", f"{fill * 100:.0f}%  "
                            f"{prices.tokens(int(fill * 1_000_000))} / 1.00M"),
                Meter(fill),
                ("tokens", "1.24M in · 38k out"),
                ("cost", prices.money(3.41)),
                ("model", "claude-opus-5 high")]

    def readout_alpha(self, now):
        left = self._bubble_until - now
        return 1.0 if left >= 0 else max(0.0, 1.0 + left / BUBBLE_FADE)

    def readout_rect(self, now):
        """Screen rect of whatever readout is showing, or None. Drives both the
        damage rectangle and the input shape, so the two cannot disagree."""
        widget = self.readout_widget()
        if not widget.visible or (widget is self.bubble and self.readout_alpha(now) <= 0):
            return None
        return self._readout_geometry(widget)

    def _readout_geometry(self, widget=None):
        """One origin for drawing, click targets and damaged/input regions."""
        widget = widget or self.readout_widget()
        c = self.creature
        body, edge = c.bbox(self.ground_y), "floor"
        if c.border_s is not None:
            edge = c.border.pose(c.border_s)[3]
        elif c.dragging:
            edge = min(((c.border_y, "ceiling"), (self.win_h - c.border_y, "floor"),
                        (c.x, "left"), (self.win_w - c.x, "right")))[1]
        if edge != "floor":                      # past the name, which is on this side too
            body = self._with_tag(body)
        about = self._about(widget)
        for sid, rect in self._avatar_rects if about else ():
            if sid == about:
                body, edge = self.drawn_rect(sid, rect), "floor"
                break
        if widget is self.bubble:
            widget.tail = {"floor": "bottom", "ceiling": "top",
                           "left": "left", "right": "right"}[edge]
        rect, tail = roam.readout_placement(body, edge, widget.size(),
                                           (self.win_w, self.win_h), BUBBLE_GAP)
        if widget is self.bubble:
            widget.tail = tail
            bx, by, bw, bh = body
            widget.tail_at = int(by + bh / 2 - rect[1] if tail in ("left", "right")
                                 else bx + bw / 2 - rect[0])
        return rect

    def _about(self, widget):
        """The session a readout is about; None for his own, or all of them."""
        return self._panel_sid if widget is self.panel else self._bubble_sid if widget is self.bubble else None

    def _with_tag(self, body):
        s = self.store.featured() if self.store else None
        mine = next((r for sid, r in self._tag_rects if s is not None and sid == s.id), None)
        if mine is None:
            return body
        x0, y0 = min(body[0], mine[0]), min(body[1], mine[1])
        x1 = max(body[0] + body[2], mine[0] + mine[2])
        y1 = max(body[1] + body[3], mine[1] + mine[3])
        return x0, y0, x1 - x0, y1 - y0

    def readout_widget(self):
        """Panel over bubble: what you point at outranks what he is saying."""
        return self.board if self.board.visible else self.panel if self.panel.visible else self.bubble

    @property
    def readout_cx(self):
        x, _y, w, _h = self._readout_geometry()
        return x + w / 2
