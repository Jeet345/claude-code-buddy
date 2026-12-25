"""The others: one small avatar per further session, and a sidekick per subagent.

Mixed into guy.Deck. Where they stand is layout.py; this walks them there,
dresses them (moods.py), and draws them.
"""

import time
from types import SimpleNamespace

import cairo

import layout
import moods
import vector
from bubble import Tag
from sessions import elide

AVATAR_EVERY = 1 / 12  # secs between redraws of a small one standing still
WALK_RATE = 2.2       # how quickly avatars and sidekicks close on their spot, 1/s
TAG_GAP = 2           # px between feet and the name under them
AVATAR_DIV = 2        # other sessions stand beside him at half his size
SIDEKICK_DIV = 3      # subagents trail behind him, smaller still


class Crowd:
    @staticmethod
    def _anim_for(s):
        mood = s.mood
        if mood.posture == "error":
            return "error"
        return (moods.outfit_of(s, mood) if mood.posture == "working" else None) or "idle"

    @staticmethod
    def _kid_anim(doing):
        """A subagent wears what it is doing too: the mod sends `Bash npm test`."""
        tool, _, rest = (doing if isinstance(doing, str) else "").partition(" ")
        return moods.costume_for(tool, {"command": rest}) or "read"

    def update_others(self, dt):
        """Lay out and step the avatars and sidekicks. Cheap: a few rects."""
        if not self.store:
            return
        c = self.creature
        featured = self.store.featured()
        others = self.store.others(featured)
        stepped_out = self._prev_featured if (featured and self._prev_featured
                                               and self._prev_featured != featured.id) else None
        self._prev_featured = featured.id if featured else None
        aw, ah = self.sp.w // AVATAR_DIV, self.sp.h // AVATAR_DIV
        # Room for the names: a place is as wide as the widest of them.
        cell = max([aw] + [self._tags[s.id].size()[0] for s in others if s.id in self._tags])
        his = self._tags.get(featured.id) if featured else None
        wide = max(self.sp.w, his.size()[0] if his else 0)
        # off on a wall or the ceiling he leaves them standing round his home spot
        anchor = c.home_x if c.border_y is not None else c.x
        row = layout.avatar_row(anchor, wide, self.ground_y, (cell, ah), len(others), self.win_w)
        ids = [s.id for s in others[:len(row.rects)]]
        if row.side < 0:
            ids.reverse()
        self._avatar_rects = [(sid, (x + (cell - aw) // 2, y, aw, h))
                              for sid, (x, y, _w, h) in zip(ids, row.rects)]
        self._more = [(row.more_at, row.more)] if row.more else []

        agents = featured.agents if featured else []
        kw, kh = self.sp.w // SIDEKICK_DIV, self.sp.h // SIDEKICK_DIV
        # One label for the lot, or a helper passes for another session.
        label = self._kids_tag
        his_colour = self.roster.colour(featured.id) if featured else None
        if agents and his_colour:
            kind = elide(str(agents[0].get("type") or "helper"), 16)
            label.set(f"agent: {kind}" if len(agents) == 1 else f"{len(agents)} agents", his_colour.rgb)
        else:
            label.set("")
        shown = min(len(agents), layout.SIDEKICK_CAP)
        lw = label.size()[0] if label.visible else 0
        over = max(0, lw - shown * (kw + layout.GAP) + layout.GAP)      # wider than they are
        krow = layout.sidekick_row(anchor, wide + over, self.ground_y, (kw, kh),
                                   len(agents), self.win_w, avoid=row.side if others else 0)
        kids = [str(a.get("id", i)) for i, a in enumerate(agents[:len(krow.rects)])]
        if krow.side < 0:
            kids.reverse()
        self._sidekick_rects = list(zip(kids, krow.rects))
        if krow.more:
            self._more.append((krow.more_at, krow.more))

        live_ids = {sid for sid, _ in self._avatar_rects}
        for sid in list(self._avatars):
            if sid not in live_ids:
                # a session that ended walks off the edge rather than vanishing;
                # one that became the featured session just merges into him
                rig = self._avatars.pop(sid)
                x = self._walk.pop(sid, None)
                if x is not None and not (featured and sid == featured.id):
                    _y, w, h = self.ground_y - self.sp.h // AVATAR_DIV, self.sp.w // AVATAR_DIV, self.sp.h // AVATAR_DIV
                    away = 1 if x > c.x else -1
                    self._leaving.append([rig, x, _y, w, h, away, 1.0])
        for sid, (tx, _y, w, _h) in self._avatar_rects:
            rig = self._avatars.get(sid)
            if rig is None:
                rig = self._avatars[sid] = vector.Rig()
                if sid == stepped_out:
                    # he was showing this one a moment ago: it steps out of him
                    self._walk[sid] = c.x - w / 2
                else:
                    # a new session walks in from beyond the far end of the row
                    side = 1 if tx > c.x else -1
                    self._walk[sid] = tx + side * (w * 2.5)
            s = self.store.sessions.get(sid)
            moving = self._ease_walk(sid, tx, dt)
            calling = self._calls.get(sid, 0.0) > time.time()
            anim = "patrol" if moving else "wave" if calling else (self._anim_for(s) if s else "idle")
            colour = self.roster.colour(sid)
            rig.scarf = colour.rgb if colour else None
            expression = s.mood.face if s else None
            rig.update(dt, SimpleNamespace(anim=anim, y_off=0.0, expression=expression,
                                           x=self._walk[sid], facing=1))
        kid_ids = {k for k, _ in self._sidekick_rects}
        for k in list(self._sidekicks):
            if k not in kid_ids:
                self._sidekicks.pop(k)
                self._walk.pop("k:" + k, None)
        doing = {str(a.get("id", i)): a.get("tool") for i, a in enumerate(agents)}
        for k, (tx, _y, w, _h) in self._sidekick_rects:
            rig = self._sidekicks.get(k)
            if rig is None:
                rig = self._sidekicks[k] = vector.Rig()
                self._walk["k:" + k] = c.x            # hatch from him, then trot off
            # sidekicks lag: ducklings, not a formation
            moving = self._ease_walk("k:" + k, tx, dt, rate=WALK_RATE * 0.55)
            anim = "patrol" if moving else self._kid_anim(doing.get(k, ""))
            rig.scarf = his_colour.rgb if his_colour else None        # whose helper it is
            rig.update(dt, SimpleNamespace(anim=anim, y_off=0.0,
                                           x=self._walk["k:" + k], facing=1))
        alive = []
        for item in self._leaving:
            rig, x, y, w, h, away, alpha = item
            item[1] = x + away * 90 * dt
            item[6] = alpha - dt * 1.4
            if item[6] > 0 and -w < item[1] < self.win_w:
                rig.update(dt, SimpleNamespace(anim="patrol", y_off=0.0, x=item[1], facing=away))
                alive.append(item)
        self._leaving = alive
        if self._hover_sid and self._hover_sid not in live_ids:
            self._hover_sid = None

    def mark_of(self, s):
        """What to put on a session's name: it waits, it failed, it is done."""
        return {4: "wait", 3: "fail"}.get(s.priority) or ("done" if self.roster.unseen(s.id) else "")

    def update_tags(self):
        """The name at every pair of feet, and where it goes this frame."""
        sessions = self.store.sessions if self.store else {}
        featured = self.store.featured() if self.store else None
        for gone in set(self._tags) - set(sessions):
            del self._tags[gone]
        for sid, s in sessions.items():
            colour = self.roster.colour(sid)
            if colour is None:
                continue                          # not on the roster until the next look
            tag = self._tags.setdefault(sid, Tag())
            name = self.roster.name(sid)
            if s.agents and s is not featured:        # his own stand beside him
                name = f"{name} +{len(s.agents)}"
            if s.jobs:
                name = f"{name} ⚙{len(s.jobs)}"
            tag.set(name, colour.rgb, self.mark_of(s))
        self._kids_rect = None
        if self._sidekick_rects and self._kids_tag.visible:
            spots = [self.drawn_rect("k:" + k, r) for k, r in self._sidekick_rects]
            left, right = min(r[0] for r in spots), max(r[0] + r[2] for r in spots)
            tw, th = self._kids_tag.size()
            x = max(2, min(self.win_w - tw - 2, (left + right - tw) // 2))
            self._kids_rect = (int(x), spots[0][1] + spots[0][3] + TAG_GAP, tw, th)
        self._tag_rects = []
        if featured is not None and featured.id in self._tags:
            self._tag_rects.append((featured.id, self._his_tag_rect(self._tags[featured.id])))
        for sid, rect in self._avatar_rects:
            if sid in self._tags and sid in sessions:
                x, y, w, h = self.drawn_rect(sid, rect)
                tw, th = self._tags[sid].size()
                self._tag_rects.append((sid, (int(x + w / 2 - tw / 2), y + h + TAG_GAP, tw, th)))

    def _his_tag_rect(self, tag):
        """Under his feet, wherever those are; beside him on a wall, where under
        his feet is off the screen."""
        c = self.creature
        tw, th = tag.size()
        if c.border_y is None:
            x, y = c.x - tw / 2, self.ground_y + TAG_GAP      # stays down when he hops
        else:
            bx, by, bw, bh = c.bbox(self.ground_y)
            edge = c.border.pose(c.border_s)[3] if c.border_s is not None else "floor"
            if edge == "left":
                x, y = bx + bw + TAG_GAP, by + bh / 2 - th / 2
            elif edge == "right":
                x, y = bx - tw - TAG_GAP, by + bh / 2 - th / 2
            else:
                x, y = bx + bw / 2 - tw / 2, by + bh + TAG_GAP
        x = max(2, min(self.win_w - tw - 2, x))
        y = max(2, min(self.ground_y + TAG_GAP, y))
        return int(x), int(y), tw, th

    def _ease_walk(self, key, target, dt, rate=WALK_RATE):
        """Move a drawn x toward its spot; True while it is still on its way."""
        x = self._walk.get(key, target)
        x += (target - x) * min(1.0, dt * rate)
        self._walk[key] = x
        return abs(target - x) > 2.0

    def drawn_rect(self, key, rect):
        x = self._walk.get(key)
        return rect if x is None else (int(x), rect[1], rect[2], rect[3])

    def other_rects(self):
        rects = [self.drawn_rect(sid, r) for sid, r in self._avatar_rects]
        rects += [self.drawn_rect("k:" + k, r) for k, r in self._sidekick_rects]
        rects += [(int(i[1]), i[2], i[3], i[4]) for i in self._leaving]
        return rects

    @staticmethod
    def _draw_small(cr, rig, x, y, w, h, facing, now, walking):
        """An avatar or sidekick. Each costs as many strokes as he does, so one
        that only stands there is painted a dozen times a second and reused."""
        pad = 24                              # hats, tools and the spark overhang
        kept = getattr(rig, "_kept", None)
        if walking:
            rig._kept = None
            rig.draw(cr, x, y, w, h, facing)
            return
        if kept is None or kept[0] != (w, h, facing) or not 0 <= now - kept[1] < AVATAR_EVERY:
            surf = cr.get_target().create_similar(cairo.CONTENT_COLOR_ALPHA,
                                                  w + pad * 2, h + pad * 2)
            rig.draw(cairo.Context(surf), pad, pad, w, h, facing)
            kept = rig._kept = ((w, h, facing), now, surf)
        cr.set_source_surface(kept[2], x - pad, y - pad)
        cr.paint()

    def draw_others(self, cr, now):
        if not self.store:
            return
        c = self.creature
        for rig, x, y, w, h, away, alpha in self._leaving:
            cr.push_group()
            rig.draw(cr, x, y, w, h, away)
            cr.pop_group_to_source()
            cr.paint_with_alpha(max(0.0, alpha))
        for sid, rect in self._avatar_rects:
            x, y, w, h = self.drawn_rect(sid, rect)
            rig = self._avatars.get(sid)
            s = self.store.sessions.get(sid)
            if rig is None or s is None:
                continue
            if abs(x - rect[0]) > 2:                  # walking: face the way he goes
                facing = 1 if rect[0] > x else -1
            else:
                facing = -1 if x + w / 2 < c.x else 1  # standing: look at him
            self._draw_small(cr, rig, x, y, w, h, facing, now, abs(x - rect[0]) > 2)
        for _k, rect in self._sidekick_rects:
            x, y, w, h = self.drawn_rect("k:" + _k, rect)
            rig = self._sidekicks.get(_k)
            if rig is not None:
                if abs(x - rect[0]) > 2:
                    facing = 1 if rect[0] > x else -1
                else:
                    facing = 1 if x < c.x else -1
                self._draw_small(cr, rig, x, y, w, h, facing, now, abs(x - rect[0]) > 2)
        cr.select_font_face("DejaVu Sans Mono")
        cr.set_font_size(11)
        for at, n in self._more:
            if at:
                cr.set_source_rgba(0.16, 0.11, 0.09, 0.85)
                cr.move_to(*at)
                cr.show_text(f"+{n}")
