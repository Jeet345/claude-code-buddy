"""The ball: a clay toy you can drag, throw, bounce and roll.

Physics comes from `physics.Body` (round, rolling, bouncier than him); this
file adds what is particular to a ball - its size, how it squashes when it hits
something, and how it is drawn in the same clay as he is.
"""

import math

import cairo

import physics
from vector import BODY, CORE, SPARK

CREAM = (0.97, 0.92, 0.84)
RADIUS = 5.5          # grid units, so the ball grows with the Size menu
SQUASH_K = 320.0      # how fast a squash springs back
SQUASH_DAMP = 14.0


class Ball:
    def __init__(self, scale, x, y):
        self.r = RADIUS * scale
        self.scale = scale
        self.body = physics.Body(x, y, self.r, self.r, restitution=0.72,
                                 friction=0.06, upright=False, round=True)
        self.held = False
        self.squash = 0.0          # 0 round .. ~0.35 flattened
        self._squash_v = 0.0
        self.squash_axis = 0.0     # angle the squash flattens along
        self.hits = 0              # counts hard hits, for whoever wants to react

    @property
    def x(self):
        return self.body.x

    @property
    def y(self):
        return self.body.y

    @property
    def moving(self):
        return self.held or not self.body.resting or abs(self.squash) > 0.002

    def rect(self, pad=0):
        r = self.r * 1.25 + pad      # a squashed ball is wider than it is round
        return (int(self.x - r), int(self.y - r), int(2 * r), int(2 * r))

    def contains(self, x, y):
        return math.hypot(x - self.x, y - self.y) <= self.r * 1.15

    # ------------------------------------------------------------------ motion
    def hold(self, x, y):
        """Carried by the pointer: no gravity, no spin, nothing to bounce off."""
        b = self.body
        self.held = True
        b.x, b.y, b.vx, b.vy = x, y, 0.0, 0.0
        b.resting = b.on_floor = False

    def throw(self, vx, vy):
        b = self.body
        self.held = False
        b.vx, b.vy = vx, vy
        b.spin = vx / max(1.0, self.r) * 0.5
        b.resting = b.on_floor = False

    def push(self, vx, vy):
        """Knocked by something: added to how it is already moving."""
        b = self.body
        b.vx += vx
        b.vy += vy
        b.resting = b.on_floor = False

    def step(self, world, dt):
        if not self.held:
            for edge, speed in world.step(self.body, dt):
                if speed > 120:
                    self.hits += 1
                    self.squash_axis = 0.0 if edge in ("floor", "ceiling") else math.pi / 2
                    self._squash_v += min(9.0, speed / 160)
        # a damped spring back to round
        self._squash_v += (-SQUASH_K * self.squash - SQUASH_DAMP * self._squash_v) * dt
        self.squash = max(-0.2, min(0.4, self.squash + self._squash_v * dt))

    # -------------------------------------------------------------------- draw
    def draw(self, cr, floor_y):
        b, r = self.body, self.r
        # Contact shadow on the floor, tighter and darker the lower it is.
        height = max(0.0, floor_y - (b.y + r))
        k = max(0.0, 1.0 - height / 500.0)
        if k > 0:
            cr.save()
            cr.translate(b.x, floor_y - 2)
            cr.scale(r * (0.6 + 0.5 * k), r * 0.22 * (0.6 + 0.4 * k))
            g = cairo.RadialGradient(0, 0, 0, 0, 0, 1)
            g.add_color_stop_rgba(0, 0.08, 0.05, 0.04, 0.35 * k)
            g.add_color_stop_rgba(1, 0.08, 0.05, 0.04, 0.0)
            cr.set_source(g)
            cr.arc(0, 0, 1, 0, 2 * math.pi)
            cr.fill()
            cr.restore()

        cr.save()
        cr.translate(b.x, b.y)
        # squash along the axis of the last hit, keeping its volume
        cr.rotate(self.squash_axis)
        cr.scale(1.0 + self.squash * 0.6, 1.0 - self.squash)
        cr.rotate(-self.squash_axis)

        # body: lit from the top left like him
        cr.arc(0, 0, r, 0, 2 * math.pi)
        g = cairo.RadialGradient(-r * 0.35, -r * 0.4, r * 0.1, 0, 0, r * 1.05)
        g.add_color_stop_rgb(0, *(min(1.0, c * 1.12) for c in SPARK))
        g.add_color_stop_rgb(0.65, *BODY)
        g.add_color_stop_rgb(1, *(c * 0.75 + k2 * 0.25 for c, k2 in zip(BODY, CORE)))
        cr.set_source(g)
        cr.fill_preserve()
        cr.save()
        cr.clip()

        # the cream band and spark turn with the ball, so rolling reads as rolling
        cr.save()
        cr.rotate(b.angle)
        cr.set_source_rgba(*CREAM, 0.92)
        cr.rectangle(-r * 1.2, -r * 0.2, r * 2.4, r * 0.4)
        cr.fill()
        cr.translate(r * 0.42, -r * 0.48)
        _spark(cr, r * 0.26)
        cr.restore()

        # shading on top of the markings so they sit on a sphere
        g = cairo.RadialGradient(-r * 0.3, -r * 0.35, r * 0.2, 0, 0, r)
        g.add_color_stop_rgba(0, 1, 1, 1, 0.0)
        g.add_color_stop_rgba(0.7, *CORE, 0.05)
        g.add_color_stop_rgba(1, *CORE, 0.38)
        cr.set_source(g)
        cr.paint()
        cr.restore()

        # gloss and outline
        cr.save()
        cr.translate(-r * 0.38, -r * 0.45)
        cr.scale(r * 0.28, r * 0.17)
        cr.arc(0, 0, 1, 0, 2 * math.pi)
        cr.set_source_rgba(1, 1, 1, 0.45)
        cr.fill()
        cr.restore()
        cr.arc(0, 0, r, 0, 2 * math.pi)
        cr.set_source_rgba(*CORE, 0.55)
        cr.set_line_width(max(1.0, self.scale * 0.5))
        cr.stroke()
        cr.restore()


def _spark(cr, size):
    """The eight-ray mark from his thinking spark, small, in cream."""
    cr.set_source_rgb(*CREAM)
    for i in range(8):
        a = i * math.pi / 4
        long = size if i % 2 == 0 else size * 0.6
        cr.save()
        cr.rotate(a)
        cr.move_to(0, -size * 0.12)
        cr.line_to(long, 0)
        cr.line_to(0, size * 0.12)
        cr.close_path()
        cr.fill()
        cr.restore()
    cr.set_source_rgb(*SPARK)
    cr.arc(0, 0, size * 0.18, 0, 2 * math.pi)
    cr.fill()
