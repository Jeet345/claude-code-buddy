#!/usr/bin/env python3
"""Him and the ball: collisions, when he goes after it, and a whole game of it.

    python3 test_play.py
"""

import math
import os
import random
import sys
import tempfile
import time

os.environ.setdefault("DECK_GUY_HOME", tempfile.mkdtemp(prefix="deckguy-play-"))
os.environ.setdefault("GDK_BACKEND", "x11")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import physics  # noqa: E402
import play  # noqa: E402
import toy  # noqa: E402

FAILED = []
PASSED = 0


def ok(label, cond, detail=""):
    global PASSED
    if cond:
        PASSED += 1
    else:
        FAILED.append(f"{label} {detail}".rstrip())


# ------------------------------------------------------------ 1. collisions
def ball_at(x, y, vx=0.0, vy=0.0):
    return physics.Body(x, y, 20, 20, vx, vy, round=True, upright=False)


b = ball_at(160, 100, vx=-600)          # 60px apart, touching at 70
dvx, dvy, hit = play.collide(b, 100, 100, 50)
ok("a ball thrown into him bounces back", b.vx > 0, b.vx)
ok("and pushes him the way it was going", dvx < 0 and abs(dvy) < 1e-9, (dvx, dvy))
ok("he is heavier, so the bump changes him less than the ball",
   abs(dvx) * 2 < abs(b.vx - -600), (dvx, b.vx))
ok("it reports how hard they met", abs(hit - 600) < 1e-6, hit)
ok("and the ball is pushed out of him", math.hypot(b.x - 100, b.y - 100) >= 70 - 1e-6)

b = ball_at(160, 100, vx=-600)
dvx, _dvy, _hit = play.collide(b, 100, 100, 50, movable=False)
ok("when he cannot be moved, nothing moves him", dvx == 0.0)
ok("and the ball takes the whole bounce", abs(b.vx - 600 * play.RESTITUTION) < 1e-6, b.vx)

b = ball_at(200, 100, vx=600)
ok("a ball already moving away is left alone", play.collide(b, 100, 100, 150)[2] == 0.0)
b = ball_at(400, 100, vx=-600)
ok("one that is not touching him is left alone", play.collide(b, 100, 100, 50)[2] == 0.0)

b = ball_at(165, 100)
b.resting = True
play.collide(b, 100, 100, 50, hvx=95)
ok("walking into a resting ball nudges it along", b.vx > 0 and not b.resting, b.vx)

# where his body is: low in his cell, turned with him
x, y, r = play.body_circle(500, 300, 0.0, 4)
ok("his body circle sits below the middle of his cell", y > 300 and x == 500)
x, y, r = play.body_circle(500, 300, math.pi, 4)
ok("and above it when he is upside down", y < 300)


# ------------------------------------------------------------ 2. when he plays
class Seq(random.Random):
    """A random source whose coin flips are scripted."""
    def __init__(self, flips):
        super().__init__(1)
        self.flips = list(flips)

    def random(self):
        return self.flips.pop(0) if self.flips else 0.99


def resting_ball(x=800):
    ball = toy.Ball(4, x, 500)
    ball.body.resting = ball.body.on_floor = True
    return ball


pm = play.Playmate(Seq([0.0]))
ball = resting_ball()
ok("a ball that just stopped is not chased yet", pm.update(100.0, ball, True, 300, 4) is None)
act = pm.update(100.0 + play.REST_BEFORE_PLAY, ball, True, 300, 4)
ok("once it has sat still a moment he goes for it", act and act[0] == "go", act)
x = act[1]
ok("approaching from his own side", x < ball.x and ball.x - x > ball.r, (x, ball.x))
vx, vy = pm.arrived(102.0, ball, x, 4)
ok("and kicks it away from where he came from, up a little", vx > 0 and vy < 0, (vx, vy))

pm = play.Playmate(Seq([0.0]))
ball = resting_ball()
pm.update(100.0, ball, True, 300, 4)
ok("nothing happens while he is not free",
   pm.update(110.0, ball, False, 300, 4) is None and not pm.chasing)

pm = play.Playmate(Seq([0.0]))
ball = resting_ball()
pm.update(100.0, ball, True, 300, 4)
pm.update(102.0, ball, True, 300, 4)
ball.held = True
ok("picking the ball up calls the chase off", pm.update(102.1, ball, True, 300, 4) == ("stop",))

pm = play.Playmate(Seq([0.99]))
ball = resting_ball()
pm.update(100.0, ball, True, 300, 4)
ok("he does not always want to play", pm.update(102.0, ball, True, 300, 4) is None)
ok("and then waits a while before thinking about it again",
   pm.update(103.0, ball, True, 300, 4) is None and pm.next_chance >= 102 + play.PLAY_GAP[0])

pm = play.Playmate(Seq([0.0] * 10))
ball = resting_ball()
pm.update(100.0, ball, True, 300, 4)
pm.update(102.0, ball, True, 300, 4)
pm.arrived(103.0, ball, 700, 4)
ball.body.resting = False
ball.hits += play.CHEER_BOUNCES
ok("a kick that bounces well earns a cheer", pm.update(104.0, ball, True, 700, 4) == ("cheer",))
ok("only the once", pm.update(104.1, ball, True, 700, 4) is None)


# ------------------------------------------------------------ 3. a game, through the window
import guy  # noqa: E402

if guy.Gdk.Display.get_default():
    from pathlib import Path
    from types import SimpleNamespace as NS
    from unittest.mock import patch
    with patch.object(guy.Deck, "_load_prefs", return_value={"roam": "border", "toast": False}), \
            patch.object(guy, "PREFS", Path(tempfile.mkdtemp()) / "prefs.json"), \
            patch.object(guy, "POS", Path(tempfile.mkdtemp()) / "pos.json"):
        d = guy.Deck(NS(demo=True, scale=4, height=460, idle_secs=10000,
                        no_shape=True, no_log=True))
        d.hide()
        guy.GLib.source_remove(d._tick_id)
        c = d.creature
        c.border_s = c.border_y = None
        c.angle = 0.0
        c.x = c.home_x = d.win_w / 2
        d.set_ball(True)
        ball = d.ball
        ball.body.x = c.x + 400
        d.playmate = play.Playmate(Seq([0.0] * 50))

        def frames(secs, now):
            for _ in range(int(secs * 60)):
                now += 1 / 60
                c._next_decision = now + 100        # only the ball moves him
                c.update(1 / 60, now)
                d.rig.update(1 / 60, c)
                ball.step(d._ball_world(), 1 / 60)
                d.update_play(now, 1 / 60)
                d.update_face(now)
            return now

        now = frames(5.0, time.time())           # from the top of the screen
        ok("the ball drops in and settles", ball.body.resting)
        start = ball.x
        kicked, chased = False, False
        for _ in range(12 * 6):
            now = frames(1 / 6, now)
            chased = chased or d.playmate.chasing
            if d.playmate.kick_at:
                kicked = True
                break
        ok("left alone with it, he goes after the ball", chased)
        ok("and kicks it", kicked)
        ok("he is pleased with himself", d._play_happy_until > now - 0.2)
        now = frames(0.5, now)
        ok("the ball really went", abs(ball.x - start) > 30, (start, ball.x))

        # throw the ball at him hard: he gets knocked off his feet
        now = frames(10, now)
        d.playmate.chasing = False
        c.set_mode("idle")
        ball.held = False
        ball.body.x, ball.body.y = c.x - 300, d.ground_y - 80
        ball.throw(2000, 0)
        knocked = False
        for _ in range(60):
            now = frames(1 / 60, now)
            knocked = knocked or c.flight is not None
        ok("a hard throw at him knocks him off his feet", knocked)
        now = frames(8, now)
        ok("and he lands again", not c.airborne)

        # at work he stands firm
        c.set_mode("working")
        x0 = c.x
        ball.body.x, ball.body.y = c.x - 300, d.ground_y - 80
        ball.throw(2000, 0)
        now = frames(1.0, now)
        ok("at work, the ball just bounces off him", not c.airborne and c.x == x0)
        ok("and he does not go chasing it", not d.playmate.chasing)
        d.hide()
else:
    print("No display: skipped the game through the window")


# ---------------------------------------------------------------------- report
print(f"\n{PASSED} passed, {len(FAILED)} failed")
for f in FAILED:
    print("  FAIL " + f)
sys.exit(1 if FAILED else 0)
