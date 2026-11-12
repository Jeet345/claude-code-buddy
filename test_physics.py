#!/usr/bin/env python3
"""Throwing physics on its own: no window, no rig.

    python3 test_physics.py
"""

import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import physics  # noqa: E402
from physics import Body, Tracker, World  # noqa: E402

FAILED = []
PASSED = 0


def ok(label, cond, detail=""):
    global PASSED
    if cond:
        PASSED += 1
    else:
        FAILED.append(f"{label} {detail}".rstrip())


W, H = 1600, 900


def world():
    return World(0, 0, W, H)


def fly(body, secs, fps=60, w=None):
    w = w or world()
    hits = []
    for _ in range(int(secs * fps)):
        hits += w.step(body, 1 / fps)
        hw, hh = body.extents()
        assert w.left - 1e-6 <= body.x - hw and body.x + hw <= w.right + 1e-6, body.x
        assert w.top - 1e-6 <= body.y - hh and body.y + hh <= w.bottom + 1e-6, body.y
    return hits


# ------------------------------------------------------------ 1. falling and landing
b = Body(800, 100, 60, 50)
hits = fly(b, 6)
ok("a dropped body falls to the floor", abs(b.y - (H - 50)) < 1e-6, b.y)
ok("bounces at least once on the way", hits and hits[0][0] == "floor", hits[:2])
ok("each bounce is lower than the one before",
   all(a[1] > c[1] for a, c in zip(hits, hits[1:])), [round(h[1]) for h in hits])
ok("and comes to rest", b.resting and b.vx == 0 and b.vy == 0)
ok("upright", b.angle == 0.0, b.angle)

# ------------------------------------------------------------ 2. walls and ceiling
b = Body(800, 450, 60, 50, vx=2400, vy=-1800, spin=9)
hits = fly(b, 8)
edges = {e for e, _ in hits}
ok("a hard throw hits the wall it was thrown at", "right" in edges, edges)
ok("and the ceiling it was thrown up at", "ceiling" in edges, edges)
ok("never leaves the screen at any frame rate", True)   # fly() asserts this
ok("and still ends up resting upright on the floor",
   b.resting and b.angle == 0.0 and abs(b.y - (H - 50)) < 1e-6, (b.resting, b.angle, b.y))
ok("bounces lose speed", all(s <= physics.MAX_THROW for _, s in hits))

b = Body(800, 450, 60, 50, vx=-2000)
fly(b, 6)
ok("thrown left it reaches the left wall and comes back", b.x < 800 and b.resting)

# a turned body touches the wall with its corner, not its upright edge
b = Body(W - 70, 450, 60, 50, angle=math.pi / 4, vx=300)
World(0, 0, W, H).step(b, 1 / 60)
ok("a turned body collides where its corner is",
   b.x + b.extents()[0] <= W + 1e-6 and b.extents()[0] > 60, b.extents())

# ------------------------------------------------------------ 3. frame-rate independence
ends = []
for fps in (30, 60, 144):
    b = Body(400, 300, 60, 50, vx=900, vy=-600, spin=3)
    fly(b, 0.5, fps=fps)
    ends.append((b.x, b.y))
spread = max(math.dist(ends[0], e) for e in ends)
ok("the same throw lands in the same place at 30, 60 and 144Hz", spread < 6, spread)

b = Body(400, 300, 60, 50, vx=900)
world().step(b, 5.0)          # a frame stalled for five seconds
ok("a stalled frame does not teleport him across the screen", b.x < 400 + 900 * 0.5, b.x)

# ------------------------------------------------------------ 4. a ball rolls instead
ball = Body(300, H - 30, 30, 30, vx=600, restitution=0.7, friction=0.08, upright=False)
ball.on_floor = True
fly(ball, 1.0)
ok("a ball keeps rolling, its spin following its speed",
   ball.vx > 0 and abs(ball.spin - ball.vx / 30) < 1e-6, (ball.vx, ball.spin))
fly(ball, 20)
ok("and stops in the end", ball.resting)

# ------------------------------------------------------------ 5. the pointer's throw
t = Tracker()
for i in range(10):
    t.add(i * 0.01, i * 10.0, 0.0)            # 1000 px/s to the right
vx, vy = t.velocity(now=0.09)
ok("release speed comes from the pointer's last moments", abs(vx - 1000) < 1 and vy == 0, (vx, vy))
ok("a pointer that stopped before letting go throws nothing", t.velocity(now=0.5) == (0.0, 0.0))

t = Tracker()
for i in range(10):
    t.add(i * 0.01, i * 200.0, 0.0)           # 20000 px/s
vx, _ = t.velocity()
ok("a twitchy flick is capped", abs(vx - physics.MAX_THROW) < 1e-6, vx)

t = Tracker()
t.add(0.0, 0, 0)
ok("one sample is no throw", t.velocity() == (0.0, 0.0))
t.add(0.0, 5, 5)
ok("two samples at the same instant are no throw", t.velocity() == (0.0, 0.0))

t = Tracker()
for i in range(500):
    t.add(i * 0.01, i, 0)
ok("the path it keeps stays short", len(t.samples) < 40, len(t.samples))

# ------------------------------------------------------------ 6. throwing him
import tempfile  # noqa: E402
import time  # noqa: E402

os.environ.setdefault("DECK_GUY_HOME", tempfile.mkdtemp(prefix="deckguy-phys-"))
os.environ.setdefault("GDK_BACKEND", "x11")
import guy  # noqa: E402
import roam  # noqa: E402
import vector  # noqa: E402


def creature():
    c = guy.Creature(vector.Sheet(4), 800, idle_secs=10_000)
    c.wrap_w, c.roam = W, "border"
    c.set_limits(c.sp.w / 2 + guy.EDGE_MARGIN, W - c.sp.w / 2 - guy.EDGE_MARGIN)
    c.border = roam.Border(W, H, c.sp.w, c.sp.h, guy.GROUND_MARGIN)
    c.grab(free=True)
    c.x, c.border_y = 800, 400
    c._next_decision = time.time() + 1000      # no wandering off after landing
    return c


def run(c, secs, now=None):
    now = now or time.time()
    for _ in range(int(secs * 60)):
        now += 1 / 60
        c.update(1 / 60, now)
        if c.border_y is not None:
            hw, hh = c.rotated_half()
            sw, sh = c.wrap_w, c.border.height
            assert hw - 1 <= c.x <= sw - hw + 1 and hh - 1 <= c.border_y <= sh - hh + 1, \
                (c.x, c.border_y, c.angle)
    return now


c = creature()
c.throw(2200, 900)             # floor first: he bounces about instead of sticking
ok("a throw puts him in the air", c.airborne and not c.dragging)
landings = c.landings
now = run(c, 0.3)
ok("he spins while he flies", abs(c.angle) > 0.3, c.angle)
now = run(c, 8, now)
ok("thrown hard he lands back on the floor, upright and still",
   not c.airborne and c.border_y is None and c.angle == 0.0, (c.airborne, c.border_y, c.angle))
ok("standing exactly where the fence lets him", c.min_x <= c.x <= c.max_x, c.x)
ok("every hard hit squashed him", c.landings > landings, (landings, c.landings))
ok("and wherever he stopped is home", c.home_x == c.x)

c = creature()
c.throw(1500, -400)
run(c, 0.2)
c.set_mode("working")
c.set_costume("build")
ok("work arriving mid-flight does not cut the throw short", c.airborne)
ok("nor dress him in the air", c.anim == "idle", c.anim)
run(c, 8)
ok("he lands, then gets to work", not c.airborne and c.mode == "working" and c.anim == "build",
   (c.airborne, c.mode, c.anim))

c = creature()
c.throw(1800, -900)
run(c, 0.3)
c.grab(free=True)
ok("grabbing him in mid-air catches him", not c.airborne and c.dragging)

c = creature()
c.idle_secs = 0
c.last_activity = 0
c.throw(900, -300)
run(c, 0.2)
ok("he does not fall asleep in mid-air", c.mode != "sleep" and c.airborne)

# a rough flight leaves him dizzy; a gentle one does not
c = creature()
c.throw(2600, 1800)            # down into the floor first, so he tumbles instead of sticking
now = run(c, 10)
ok("a hard throw that bangs him about leaves him dizzy",
   c.dizzy_until > now - 10 and c._knocks > guy.DIZZY_KNOCKS, (c._knocks, c.dizzy_until))
c = creature()
c.x, c.border_y = 800, H - 200
c.throw(400, 0)
now = run(c, 6)
ok("a gentle toss does not", c.dizzy_until == 0.0, c._knocks)

c = creature()
c.dizzy_until = time.time() + 1.5
c._next_decision = 0
before = c.x
run(c, 1)
ok("dizzy, he stays put instead of wandering off", c.x == before and c.mode == "idle")
ok("and his dizziness wears off over time", 0 < c.dizzy < 1, c.dizzy)
c.set_mode("working")
ok("work snaps him out of it", c.dizzy == 0)

# thrown at a wall or the ceiling, he sticks where he lands
c = creature()
c.x, c.border_y = W - 300, 450
c.throw(650, -250)
now = run(c, 2)
ok("a toss at a wall ends stuck to it",
   not c.airborne and c.border_s is not None and c.border.pose(c.border_s)[3] == "right",
   (c.airborne, c.border_s and c.border.pose(c.border_s)[3]))
ok("in the wall pose, not half way through the swing",
   (c.x, c.border_y, c.angle) == c.border.pose(c.border_s)[:3])
c = creature()
c.x, c.border_y = 800, 300
c.throw(0, -1100)              # reaches the ceiling at about 540 px/s
run(c, 2)
ok("tossed up, he hangs from the ceiling",
   c.border_s is not None and c.border.pose(c.border_s)[3] == "ceiling")
c = creature()
c.x, c.border_y = W - 300, 450
c.throw(1400, -100)
now = run(c, 3)
ok("thrown hard at a wall he still sticks, no bounce back",
   not c.airborne and c.border_s is not None and c.border.pose(c.border_s)[3] == "right")
ok("and not dizzy from a throw like that", c.dizzy == 0)
c = creature()
c.x, c.border_y = W - 300, 450
c.throw(2600, -100)
now = run(c, 0.5)
ok("thrown as hard as he can be, he sticks and sees stars",
   c.border_s is not None and c.dizzy_until > now)
c = creature()
c.x, c.border_y = 800, 400
c.throw(-2600, -2000)
run(c, 3)
ok("thrown at the top-left he sticks up there too",
   c.border_s is not None and c.border.pose(c.border_s)[3] in ("left", "ceiling"))
c = creature()
c.x, c.border_y = 800, H - 300
c.throw(1000, 1500)
run(c, 8)
ok("but once he has hit the floor first, he tumbles on down to it",
   c.border_s is None and not c.airborne)
c = creature()
c.x, c.border_y = W - 300, 450
c.set_mode("working")
c.throw(650, -250)
run(c, 6)
ok("with work waiting he does not stop on the wall", c.border_s is None and not c.airborne)
c = creature()
c.roam = "floor"
c.x, c.border_y = W - 300, 450
c.throw(650, -250)
run(c, 6)
ok("and only Whole border mode lets him hold on", c.border_s is None)

# through the window: a fast drag that lets go mid-move is a throw
if guy.Gdk.Display.get_default():
    from types import SimpleNamespace as NS
    from unittest.mock import patch
    import cairo as cairo_mod
    from pathlib import Path
    with patch.object(guy.Deck, "_load_prefs", return_value={"roam": "border", "toast": False}), \
            patch.object(guy, "PREFS", Path(tempfile.mkdtemp()) / "prefs.json"), \
            patch.object(guy, "POS", Path(tempfile.mkdtemp()) / "pos.json"):
        d = guy.Deck(NS(demo=True, scale=4, height=460, idle_secs=10000,
                        no_shape=True, no_log=True))
        d.hide()
        guy.GLib.source_remove(d._tick_id)
        c = d.creature
        c._next_decision = time.time() + 1000      # no strolling off after landing
        bx, by, bw, bh = c.body_bbox(d.ground_y)
        cx, cy = bx + bw / 2, by + bh / 2

        def drag(step_px, pause=0.0):
            d.on_press(None, NS(button=1, x=cx, y=cy, x_root=500, y_root=500))
            for i in range(1, 8):
                d.on_motion(None, NS(button=1, x=cx, y=cy, x_root=500 + i * step_px,
                                     y_root=500 - i * step_px))
                time.sleep(0.01)
            time.sleep(pause)
            d.on_release(None, NS(button=1, x=cx, y=cy, x_root=500 + 7 * step_px,
                                  y_root=500 - 7 * step_px))

        drag(25)
        ok("a fast drag that lets go mid-move throws him", c.flight is not None)
        run(c, 10)
        ok("and sticks where it carried him, up and to the right",
           not c.airborne and c.border_s is not None
           and c.border.pose(c.border_s)[3] in ("right", "ceiling"))
        c.border_s = c.border.floor_distance(d.win_w / 2)
        c.pose_on_border()
        bx, by, bw, bh = c.body_bbox(d.ground_y)
        cx, cy = bx + bw / 2, by + bh / 2
        drag(25, pause=0.2)
        ok("stopping before letting go is a drop, not a throw", c.flight is None)

        # ---- the ball
        ok("no ball until you ask for one", d.ball is None)
        d.set_ball(True)
        ball = d.ball
        ok("Toys -> Ball drops one in from the top", ball and ball.y < d.win_h / 4)
        world = d._ball_world()
        for _ in range(60 * 12):
            ball.step(world, 1 / 60)
        ok("it bounces and comes to rest on his floor",
           ball.body.resting and abs(ball.y + ball.r - d.ground_y) < 1e-6, (ball.y, d.ground_y))
        ok("hard bounces were counted", ball.hits > 0)

        # drag and throw it
        bx, by = ball.x, ball.y
        d.on_press(None, NS(button=1, x=bx, y=by, x_root=0, y_root=0))
        ok("pressing on the ball picks it up, not him", ball.held and not c.dragging)
        for i in range(1, 8):
            d.on_motion(None, NS(button=1, x=bx + i * 20, y=by - i * 30, x_root=0, y_root=0))
            time.sleep(0.01)
        ok("held, it follows the pointer", abs(ball.x - (bx + 140)) < 1e-6)
        d.on_release(None, NS(button=1, x=bx + 140, y=by - 210, x_root=0, y_root=0))
        ok("let go mid-move, it flies", not ball.held and ball.body.speed > 300, ball.body.speed)
        for _ in range(60 * 20):
            ball.step(world, 1 / 60)
            ok_inside = (ball.r - 1e-6 <= ball.x <= d.win_w - ball.r + 1e-6
                         and ball.r - 1e-6 <= ball.y <= d.ground_y - ball.r + 1e-6)
            if not ok_inside:
                break
        ok("and never leaves the screen", ok_inside, (ball.x, ball.y))
        ok("and settles again", ball.body.resting)

        # stays put when let go still; hovering it is not hovering him
        bx, by = ball.x, ball.y
        d.on_press(None, NS(button=1, x=bx, y=by, x_root=0, y_root=0))
        d.on_release(None, NS(button=1, x=bx, y=by, x_root=0, y_root=0))
        for _ in range(30):
            ball.step(world, 1 / 60)
        ok("a click on the ball does not throw it", abs(ball.x - bx) < 1, (bx, ball.x))
        d.on_motion(None, NS(button=0, x=ball.x, y=ball.y, x_root=0, y_root=0))
        ok("hovering the ball does not open his panel", not d._hover)

        # it catches clicks, and is in the drawing
        shapes = []
        with patch.object(d, "get_window", return_value=NS(
                input_shape_combine_region=lambda region, x, y: shapes.append(region))):
            d.args.no_shape = False
            d._update_input_shape(c.bbox(d.ground_y))
            d.args.no_shape = True
        ok("the ball is part of the click-through shape",
           shapes and shapes[0].contains_point(int(ball.x), int(ball.y)))
        surf = cairo_mod.ImageSurface(cairo_mod.FORMAT_ARGB32, d.win_w, d.win_h)
        d.on_draw(None, cairo_mod.Context(surf))
        stride, data = surf.get_stride(), surf.get_data()
        alpha = data[int(ball.y) * stride + int(ball.x) * 4 + 3]
        ok("and it is drawn", alpha == 255, alpha)

        # remembered, and put away
        d._save_prefs()
        ok("whether he has a ball is remembered", guy.json.loads(guy.PREFS.read_text())["ball"])
        d.set_ball(False)
        ok("putting it away removes it", d.ball is None)
        d.hide()


# ---------------------------------------------------------------------- report
print(f"\n{PASSED} passed, {len(FAILED)} failed")
for f in FAILED:
    print("  FAIL " + f)
sys.exit(1 if FAILED else 0)
