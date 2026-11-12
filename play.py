"""Him and the ball: bumping into each other, and when he goes after it.

No GTK and no drawing. `collide` is the physics between the two; `Playmate`
decides when he notices the ball, walks over and kicks it, and when a good
bounce is worth a celebratory hop. The window calls `Playmate.update` once a
tick and does what it says.
"""

import math
import random

BALL_MASS = 1.0
HIS_MASS = 3.0
RESTITUTION = 0.6
KNOCK_SPEED = 160       # px/s handed to him before a hit knocks him off his feet
KICK_SPEED = (550, 950)  # px/s along the floor
KICK_LIFT = (250, 650)   # px/s upward
REST_BEFORE_PLAY = 1.2  # secs the ball must sit still before he goes after it
PLAY_CHANCE = 0.6       # of his chances to play, how many he takes
PLAY_GAP = (6.0, 14.0)  # secs between chances
CHEER_WINDOW = 2.5      # secs after a kick in which bounces count towards a cheer
CHEER_BOUNCES = 2


def body_circle(x, y, angle, scale):
    """The circle his visible body fills, in window coordinates.

    His drawing cell has empty room above his head for hats; the body itself
    sits low in it, so the circle's centre is pushed down from the cell's centre
    (and turned with him when he is on a wall or flying).
    """
    off = 6.0 * scale
    return x - math.sin(angle) * off, y + math.cos(angle) * off, 11.0 * scale


def collide(ball, cx, cy, cr, hvx=0.0, hvy=0.0, movable=True):
    """Bounce the ball (a `physics.Body` with radius `hw`) off his circle.

    He is moving at (hvx, hvy). Returns (dvx, dvy, speed): the change to his
    velocity (zero when he cannot be moved - working, say) and how hard they met.
    Mutates the ball.
    """
    dx, dy = ball.x - cx, ball.y - cy
    dist = math.hypot(dx, dy)
    overlap = ball.hw + cr - dist
    if overlap <= 0:
        return 0.0, 0.0, 0.0
    if dist < 1e-6:
        dx, dy, dist = 0.0, -1.0, 1.0
    nx, ny = dx / dist, dy / dist
    ball.x += nx * overlap
    ball.y += ny * overlap
    vn = (ball.vx - hvx) * nx + (ball.vy - hvy) * ny
    if vn >= 0:
        return 0.0, 0.0, 0.0                  # already separating
    if movable:
        j = -(1 + RESTITUTION) * vn / (1 / BALL_MASS + 1 / HIS_MASS)
        ball_dv, his_dv = j / BALL_MASS, -j / HIS_MASS
    else:
        ball_dv, his_dv = -(1 + RESTITUTION) * vn, 0.0
    ball.vx += nx * ball_dv
    ball.vy += ny * ball_dv
    ball.resting = ball.on_floor = False
    ball.spin += (ball.vx - hvx) / max(1.0, ball.hw) * 0.3
    return nx * his_dv, ny * his_dv, -vn


class Playmate:
    """When to go after the ball, and what to do on arriving."""

    def __init__(self, rng=random):
        self.rng = rng
        self.rest_since = None
        self.next_chance = 0.0
        self.chasing = False
        self.kick_at = None          # (time, ball hits then)
        self.cheered = True

    def target(self, ball, him_x, scale):
        """Where to stand to kick it away from where he is coming from."""
        side = -1 if him_x < ball.x else 1
        return ball.x + side * (11.0 * scale + ball.r + 2), -side

    def update(self, now, ball, free, him_x, scale):
        """One decision per tick. `free` says he could play right now (idle,
        on the floor, not dizzy, nobody waiting on him).

        Returns one of: None, ("go", x), ("kick", vx, vy), ("cheer",), ("stop",).
        """
        b = ball.body
        settled = b.resting and not ball.held
        if not settled:
            self.rest_since = None
        elif self.rest_since is None:
            self.rest_since = now

        if self.chasing:
            if not free or ball.held or not b.on_floor or b.speed > 300:
                self.chasing = False
                return ("stop",)
            x, _away = self.target(ball, him_x, scale)
            return ("go", x)

        if self.kick_at and not self.cheered:
            t, hits = self.kick_at
            if now - t > CHEER_WINDOW:
                self.cheered = True
            elif ball.hits - hits >= CHEER_BOUNCES and free:
                self.cheered = True
                if self.rng.random() < 0.5:
                    return ("cheer",)

        if (free and settled and now - self.rest_since >= REST_BEFORE_PLAY
                and now >= self.next_chance):
            keen = self.rng.random() < PLAY_CHANCE
            self.next_chance = now + self.rng.uniform(*PLAY_GAP)
            if keen:
                self.chasing = True
                x, _away = self.target(ball, him_x, scale)
                return ("go", x)
        return None

    def arrived(self, now, ball, him_x, scale):
        """He got there: the kick, as a velocity for the ball."""
        self.chasing = False
        _x, away = self.target(ball, him_x, scale)
        self.kick_at = (now, ball.hits)
        self.cheered = False
        self.rest_since = None
        return (away * self.rng.uniform(*KICK_SPEED), -self.rng.uniform(*KICK_LIFT))
