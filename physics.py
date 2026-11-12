"""Throwing physics: bodies that fly, spin, bounce off the screen edges and settle.

Pure Python, no GTK and no drawing, so every rule here is testable on its own.
The window hands in its size and the pointer's recent path; what comes back is
where a body is, which way up it is, and what it just hit and how hard.

Steps are fixed at 1/120s whatever the frame rate, so a throw travels the same
way at 30Hz, at 60Hz, and across a frame the compositor dropped.
"""

import math

GRAVITY = 2000.0      # px/s^2, close to his existing fall
AIR_DRAG = 0.35       # fraction of speed lost per second in the air
STEP = 1 / 120        # fixed physics step, seconds
MAX_STEPS = 48        # never simulate more than 0.4s in one go (a stalled frame)
MAX_THROW = 2600.0    # px/s - a twitchy flick must not launch him into orbit
REST_SPEED = 40.0     # below this, a bounce off the floor becomes sitting on it
SETTLE_SPEED = 12.0   # and below this along the floor, he has stopped
TRACK_SECS = 0.08     # how far back the pointer's path counts towards a throw


class Body:
    """Something thrown: centre position, velocity, spin and angle.

    `hw`/`hh` are half the upright width and height; the box it collides with
    is that rectangle turned to the current angle, so a spinning body touches
    the edges where its corners actually are.
    """

    def __init__(self, x, y, hw, hh, vx=0.0, vy=0.0, spin=0.0, angle=0.0,
                 restitution=0.45, friction=0.35, upright=True, round=False):
        self.x, self.y = float(x), float(y)
        self.vx, self.vy = float(vx), float(vy)
        self.spin, self.angle = float(spin), float(angle)
        self.hw, self.hh = float(hw), float(hh)
        self.restitution = restitution
        self.friction = friction
        self.upright = upright      # rights itself on the floor (him), or rolls (a ball)
        self.round = round          # a circle: turning it changes nothing it touches with
        self.on_floor = False
        self.resting = False

    @property
    def speed(self):
        return math.hypot(self.vx, self.vy)

    def extents(self):
        """Half width and height of the turned box."""
        if self.round:
            return self.hw, self.hh
        c, s = abs(math.cos(self.angle)), abs(math.sin(self.angle))
        return c * self.hw + s * self.hh, s * self.hw + c * self.hh


class World:
    """The screen as a box with four walls."""

    def __init__(self, left, top, right, bottom, gravity=GRAVITY):
        self.left, self.top, self.right, self.bottom = left, top, right, bottom
        self.gravity = gravity

    def step(self, body, dt):
        """Advance `body` by `dt` seconds. Returns [(edge, speed), ...] impacts,
        the speed being how fast it was going into that edge."""
        if body.resting:
            return []
        hits = []
        dt = min(dt, MAX_STEPS * STEP)
        steps = max(1, int(round(dt / STEP)))
        for _ in range(steps):
            self._tick(body, dt / steps, hits)
            if body.resting:
                break
        return hits

    def _tick(self, b, h, hits):
        if not b.on_floor:
            b.vy += self.gravity * h
            drag = max(0.0, 1.0 - AIR_DRAG * h)
            b.vx *= drag
            b.vy *= drag
        b.x += b.vx * h
        b.y += b.vy * h
        b.angle += b.spin * h

        # Turning can swing a corner into an edge with no speed towards it, so
        # every overlap is pushed out; only motion into the edge bounces.
        hw, hh = b.extents()
        if b.x - hw < self.left:
            b.x = self.left + hw
            if b.vx < 0:
                hits.append(("left", -b.vx))
                b.vx = -b.vx * b.restitution
                b.spin = -b.spin * 0.6 + b.vy * 0.002
        elif b.x + hw > self.right:
            b.x = self.right - hw
            if b.vx > 0:
                hits.append(("right", b.vx))
                b.vx = -b.vx * b.restitution
                b.spin = -b.spin * 0.6 - b.vy * 0.002
        if b.y - hh < self.top:
            b.y = self.top + hh
            if b.vy < 0:
                hits.append(("ceiling", -b.vy))
                b.vy = -b.vy * b.restitution
                b.spin = -b.spin * 0.6
        elif b.y + hh >= self.bottom:
            if b.vy > 0 and not b.on_floor:
                if b.vy > REST_SPEED:
                    hits.append(("floor", b.vy))
                    b.vy = -b.vy * b.restitution
                    # the floor grabs the bottom of him: sliding becomes spin
                    b.vx *= 1.0 - b.friction * 0.5
                    b.spin = b.spin * 0.5 + b.vx * 0.004
                else:
                    b.vy = 0.0
                    b.on_floor = True
            b.y = self.bottom - hh
        if b.on_floor:
            self._slide(b, h)

    def _slide(self, b, h):
        """On the floor: friction stops the slide, and he turns back upright
        (a ball keeps rolling instead, its spin tied to its speed)."""
        b.vy = 0.0
        decel = self.gravity * b.friction * h
        b.vx = 0.0 if abs(b.vx) <= decel else b.vx - math.copysign(decel, b.vx)
        if b.upright:
            # ease to the nearest upright angle, the way a box tips onto a face
            target = round(b.angle / (2 * math.pi)) * 2 * math.pi
            b.spin = 0.0
            b.angle += (target - b.angle) * min(1.0, h * 14.0)
            if abs(b.angle - target) < 0.01:
                b.angle = 0.0
        else:
            b.spin = b.vx / max(1.0, b.hw)
        b.y = self.bottom - b.extents()[1]
        if abs(b.vx) < SETTLE_SPEED and (not b.upright or b.angle == 0.0):
            b.vx = 0.0
            b.resting = True


class Tracker:
    """The pointer's recent path, for the velocity it lets go with."""

    def __init__(self):
        self.samples = []

    def clear(self):
        self.samples = []

    def add(self, t, x, y):
        self.samples.append((t, x, y))
        cut = t - TRACK_SECS * 3
        while len(self.samples) > 2 and self.samples[0][0] < cut:
            self.samples.pop(0)

    def velocity(self, now=None):
        """(vx, vy) over the last TRACK_SECS, capped at MAX_THROW. A pointer that
        stopped before letting go throws nothing."""
        if len(self.samples) < 2:
            return 0.0, 0.0
        t1, x1, y1 = self.samples[-1]
        if now is not None and now - t1 > TRACK_SECS:
            return 0.0, 0.0
        old = [s for s in self.samples if t1 - s[0] <= TRACK_SECS]
        t0, x0, y0 = old[0] if len(old) > 1 else self.samples[-2]
        if t1 - t0 <= 1e-4:
            return 0.0, 0.0
        vx, vy = (x1 - x0) / (t1 - t0), (y1 - y0) / (t1 - t0)
        speed = math.hypot(vx, vy)
        if speed > MAX_THROW:
            vx, vy = vx * MAX_THROW / speed, vy * MAX_THROW / speed
        return vx, vy
