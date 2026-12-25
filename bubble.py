#!/usr/bin/env python3
"""The speech bubble and the hover panel.

Text is the first non-pixel thing in a pixel-art scene, so the two halves are
treated differently on purpose:

    the frame   drawn as blocks of `scale` pixels - the same grid his sprite is
                on, so the border and the tail read as part of his world
    the text    drawn natively, antialiased and hinted, at a size you can read

The first version rendered everything 1-bit at 8px and scaled it up with the
creature. That magnified broken glyphs: `sheet.png` came out mangled and the
bubble was twice the width it needed to be. Text is the one thing here that has
to be legible before it is stylish.

    bubble = Bubble(scale)
    bubble.set("Bash pytest -q", "7s")
    bubble.draw(cr, centre_x, bottom_y, win_w, alpha)
"""

import math

import cairo

FONT = "DejaVu Sans Mono"          # falls back to the default mono if absent
SIZE = 12                          # native px; ~2/3 the height of one body cell
PAD = 11                           # px between the surface edge and the text
GAP = 6                            # px between the label and the timer
LEAD = 3                           # px of extra leading between panel rows

PAPER = (0.941, 0.929, 0.894)      # #F0EDE4 - the chef-hat white, so it belongs
INK = (0.16, 0.11, 0.09)
DIM = (0.38, 0.30, 0.26)           # the timer, and the panel's labels
EDGE = (0.494, 0.227, 0.141)       # #7E3A24 - the body outline colour
GHOST = (0.78, 0.75, 0.70)         # a value we are not sure of, or a stale price

# Meter fill, by how alarming the number is. The thresholds live here rather
# than at the call site so phase 7's budget bar inherits the same three colours
# and the same meaning: green is fine, amber is "start thinking about it", red
# is "this is about to happen to you".
WARN, HIGH = 0.75, 0.90
BAR_OK = (0.42, 0.55, 0.33)        # olive, close enough to the palette to belong
BAR_WARN = (0.80, 0.58, 0.18)
BAR_HIGH = (0.72, 0.24, 0.18)


def bar_colour(fill):
    return BAR_HIGH if fill >= HIGH else BAR_WARN if fill >= WARN else BAR_OK


class Meter:
    """A full-width bar row. `Panel.set([Meter(0.68), ...])`.

    Its own row rather than a widget inside the value column: at this size a
    bar with text on top of it is unreadable, and a bar squeezed beside text is
    too short to read as a proportion. Given a whole row it is honest at a
    glance, which is the only thing a fill gauge is for.
    """

    __slots__ = ("fill", "dim")

    def __init__(self, fill, dim=False):
        self.fill = min(1.0, max(0.0, float(fill or 0.0)))
        self.dim = bool(dim)          # drawn grey when the number is a guess

    def key(self):
        return ("meter", round(self.fill, 3), self.dim)


def place(centre_x, bottom_y, w, h, win_w):
    """Where a readout of this size goes: centred on him, never off an edge.

    One implementation, used by the drawing, by the damage rectangle and by the
    input shape - if those three disagreed you would get a bubble you cannot
    hover, or one that leaves smears behind when it moves.
    """
    x = max(2, min(int(centre_x - w / 2), win_w - w - 2))
    return x, max(2, int(bottom_y - h))


def _font(cr):
    cr.select_font_face(FONT, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    cr.set_font_size(SIZE)
    opts = cairo.FontOptions()
    opts.set_antialias(cairo.ANTIALIAS_GRAY)
    opts.set_hint_style(cairo.HINT_STYLE_FULL)      # snap stems to the pixel grid
    opts.set_hint_metrics(cairo.HINT_METRICS_ON)
    cr.set_font_options(opts)


_probe = cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1))
_font(_probe)
ASCENT, DESCENT = _probe.font_extents()[0], _probe.font_extents()[1]
TEXT_H = int(ASCENT + DESCENT)


def _width(text):
    return _probe.text_extents(text).x_advance if text else 0.0


TAIL_ROWS = 3          # blocks tall; the tail is TAIL_ROWS * scale px
RADIUS = 9             # px corner radius of every readout
SHADOW = 4             # px the soft shadow reaches below a readout
INSET = 2              # px between the surface edge and the frame


def _rounded(cr, x, y, w, h, r):
    r = min(r, w / 2, h / 2)
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 1.5 * math.pi)
    cr.close_path()


def _frame(cr, w, h, px, tail=True):
    """A soft card: rounded, a warm paper gradient, a hairline edge, a shadow
    that falls below it, and - for the bubble - a tail curving down to him.

    This replaced a frame drawn in `px` blocks from the pixel-sprite days. The
    body has been smooth vector art for a while, and a pixel frame beside it
    read as two different games stuck together.
    """
    x, y = INSET, 1
    fw, fh = w - INSET * 2, h - 1 - SHADOW
    cx = w / 2
    tail_h = px * TAIL_ROWS

    def outline():
        _rounded(cr, x, y, fw, fh, RADIUS)
        if tail:
            cr.new_sub_path()
            cr.move_to(cx - 9, y + fh - 1)
            cr.curve_to(cx - 4, y + fh + tail_h * 0.35, cx - 2, y + fh + tail_h * 0.75,
                        cx, y + fh + tail_h)
            cr.curve_to(cx + 2, y + fh + tail_h * 0.6, cx + 6, y + fh + tail_h * 0.25,
                        cx + 10, y + fh - 1)
            cr.close_path()

    # shadow: a few widening, fading copies - a blur without a blur
    for i, a in enumerate((0.10, 0.07, 0.04)):
        cr.save()
        cr.translate(0, 1.5 + i)
        _rounded(cr, x - i * 0.5, y + i * 0.5, fw + i, fh, RADIUS + i)
        cr.set_source_rgba(0.12, 0.06, 0.04, a)
        cr.fill()
        cr.restore()

    cr.set_fill_rule(cairo.FILL_RULE_WINDING)
    outline()
    g = cairo.LinearGradient(0, y, 0, y + fh)
    g.add_color_stop_rgba(0.0, 1.0, 0.99, 0.96, 0.98)
    g.add_color_stop_rgba(1.0, *PAPER, 0.98)
    cr.set_source(g)
    cr.fill_preserve()
    cr.set_source_rgba(*EDGE, 0.55)
    cr.set_line_width(1.0)
    cr.stroke()
    # re-fill the seam where the tail joins, so no stroke crosses it
    if tail:
        cr.rectangle(cx - 8, y + fh - 2.5, 17, 2.2)
        cr.set_source_rgba(*PAPER, 1.0)
        cr.fill()


def _round_up(n, px):
    return ((int(n) + px - 1) // px) * px


BAR_H = 9              # px tall including the 1px track outline
BAR_MIN = 150          # px; a bar shorter than this cannot show a proportion


def _bar(cr, x, y, w, meter):
    """A track with a fill. Drawn in flat px, not blocks - a meter quantised to
    the sprite grid jumps in 3% steps and reads as broken rather than stylised."""
    x, y, w = int(x), int(y), int(w)
    _rounded(cr, x, y, w, BAR_H, BAR_H / 2)
    cr.set_source_rgba(*DIM, 0.18)
    cr.fill()
    filled = (w - 2) * meter.fill
    if filled <= 1:
        return
    _rounded(cr, x + 1, y + 1, max(BAR_H - 2, filled), BAR_H - 2, (BAR_H - 2) / 2)
    cr.set_source_rgb(*(GHOST if meter.dim else bar_colour(meter.fill)))
    cr.fill()


class _Readout:
    """Shared caching and blitting. Subclasses only build the surface."""

    def __init__(self, scale):
        self.scale = scale
        self._surface = None
        self._key = None
        self._size = (0, 0)

    def _cached(self, key, build):
        if key != self._key or self._surface is None:
            self._surface = build()
            self._key = key
            self._size = (self._surface.get_width(), self._surface.get_height())
        return self._surface

    def size(self):
        self._build()
        return self._size

    def draw(self, cr, centre_x, bottom_y, win_w, alpha=1.0, scale=1.0, origin=None):
        """`scale` grows it from the side facing him - the pop-in on arrival.
        The returned rect is the resting one; the caller pads its damage."""
        if not self.visible or alpha <= 0.01:
            return None
        surf = self._build()
        w, h = surf.get_width(), surf.get_height()
        x, y = origin if origin is not None else place(centre_x, bottom_y, w, h, win_w)
        cr.save()
        if abs(scale - 1.0) > 0.002:
            tail = getattr(self, "tail", "bottom")
            ax = x if tail == "left" else x + w if tail == "right" else x + w / 2
            ay = y if tail == "top" else y + h / 2 if tail in ("left", "right") else y + h
            cr.translate(ax, ay)
            cr.scale(scale, scale)
            cr.translate(-ax, -ay)
        cr.set_source_surface(surf, x, y)
        cr.paint_with_alpha(alpha)
        cr.restore()
        return (x, y, w, h)


DOT = 5                # px radius of a session's colour in the bubble
TAG_SIZE = 10          # px: a tag is read up close or not at all
TAG_H = 15             # px tall
MARKS = {"wait": ("!", BAR_WARN), "fail": ("×", BAR_HIGH), "done": ("✓", None)}


def _dot(cr, x, y, r, rgb):
    cr.new_sub_path()
    cr.arc(x, y, r, 0, math.tau)
    cr.set_source_rgb(*rgb)
    cr.fill_preserve()
    cr.set_source_rgb(*(c * 0.6 for c in rgb))
    cr.set_line_width(1.0)
    cr.stroke()


class Tag(_Readout):
    """The name under his feet, in his session's colour.

    Plain paper with a dot while there is nothing to say. Filled with the colour
    and ticked once the session has finished and you have not looked yet: that
    is the one state worth seeing from the other side of the desk.
    """

    def __init__(self):
        super().__init__(1)
        self.set("")

    def set(self, name, rgb=(0.5, 0.5, 0.5), mark=""):
        self.name, self.rgb, self.mark = name or "", rgb, mark

    @property
    def visible(self):
        return bool(self.name)

    def key(self):
        return (self.name, self.rgb, self.mark)

    def _build(self):
        return self._cached(self.key(), self._render)

    def _render(self):
        def font(cr):
            _font(cr)
            cr.select_font_face(FONT, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
            cr.set_font_size(TAG_SIZE)

        probe = cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1))
        font(probe)
        tw = probe.text_extents(self.name).x_advance
        up, down = probe.font_extents()[:2]
        full = self.mark == "done"
        sign, sign_rgb = MARKS.get(self.mark, ("", None))
        lead = 0 if full else 10
        w = int(tw + 12 + lead + (13 if sign else 0))
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, TAG_H)
        cr = cairo.Context(surf)
        _rounded(cr, 0.5, 0.5, w - 1, TAG_H - 1, (TAG_H - 1) / 2)
        cr.set_source_rgba(*(self.rgb if full else PAPER), 0.96)
        cr.fill_preserve()
        cr.set_source_rgb(*(c * 0.6 for c in self.rgb))
        cr.set_line_width(1.0)
        cr.stroke()
        # dark lettering on the pale colours, light on the rest
        pale = 0.30 * self.rgb[0] + 0.59 * self.rgb[1] + 0.11 * self.rgb[2] > 0.60
        ink = INK if pale or not full else (1.0, 1.0, 1.0)
        base = (TAG_H + up - down) / 2
        if not full:
            _dot(cr, 9, TAG_H / 2, 3.2, self.rgb)
        font(cr)
        cr.set_source_rgb(*ink)
        cr.move_to(6 + lead, base)
        cr.show_text(self.name)
        if sign:
            at = 6 + lead + tw + 4
            if sign_rgb:                           # a solid chip: amber text on paper is faint
                _rounded(cr, at - 1, 2.5, 9, TAG_H - 5, 3)
                cr.set_source_rgb(*sign_rgb)
                cr.fill()
            cr.set_source_rgb(*((1.0, 1.0, 1.0) if sign_rgb else ink))
            cr.move_to(at + 0.5, base)
            cr.show_text(sign)
        return surf


class Board(_Readout):
    """Every session in one card, a line each, yours to click.

    rows    [(sid, rgb, name, mark, (doing, how long, context, cost)), ...]
    foot    lines under them, about all of them
    """

    HEAD = ("doing", "for", "context", "cost")

    def __init__(self, scale):
        super().__init__(scale)
        self.rows, self.foot, self.over = [], [], None

    def set(self, rows, foot=()):
        self.rows, self.foot = list(rows), list(foot)

    @property
    def visible(self):
        return bool(self.rows)

    def key(self):
        return (tuple((r[0],) + tuple(r[2:]) for r in self.rows), tuple(self.foot), self.over)

    ROW_H = TEXT_H + 8

    def row_at(self, y):
        """The session on the line `y` px down from the top of the card."""
        i = int((y - PAD - TEXT_H - 4) // self.ROW_H)
        return self.rows[i][0] if y >= PAD + TEXT_H + 4 and 0 <= i < len(self.rows) else None

    def _build(self):
        return self._cached((self.key(), self.scale), self._render)

    def _render(self):
        gap = 16
        name_w = max(_width(r[2]) for r in self.rows)
        cols = [max([_width(self.HEAD[i])] + [_width(r[4][i]) for r in self.rows]) for i in range(4)]
        lead = 20                                   # the dot, or the mark in its place
        w = PAD * 2 + INSET * 2 + lead + name_w + sum(c + gap for c in cols)
        w = int(max([w] + [_width(f) + PAD * 2 + INSET * 2 for f in self.foot]))
        top = PAD + TEXT_H + 4
        foot_h = len(self.foot) * (TEXT_H + LEAD) + (6 if self.foot else 0)
        h = int(top + self.ROW_H * len(self.rows) + foot_h + PAD - 4 + SHADOW)
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
        cr = cairo.Context(surf)
        _frame(cr, w, h, self.scale, tail=False)
        cr.translate(INSET, 0)
        _font(cr)

        def cells(texts, base, rgb):
            x = PAD + lead + name_w + gap
            cr.set_source_rgb(*rgb)
            for i, (text, c) in enumerate(zip(texts, cols)):
                cr.move_to(x if i == 0 else x + c - _width(text), base)     # figures line up right
                cr.show_text(text)
                x += c + gap

        cells(self.HEAD, PAD + ASCENT, DIM)
        for i, (sid, rgb, name, mark, texts) in enumerate(self.rows):
            y = top + i * self.ROW_H
            base = y + 4 + ASCENT
            if sid == self.over:
                _rounded(cr, PAD - 5, y, w - INSET * 2 - PAD * 2 + 10, self.ROW_H, 5)
                cr.set_source_rgba(*rgb, 0.18)
                cr.fill()
            mid = y + self.ROW_H / 2
            sign, sign_rgb = MARKS.get(mark, ("", None))
            if sign:
                _rounded(cr, PAD - 1, mid - 7, 14, 14, 4)
                cr.set_source_rgb(*(sign_rgb or rgb))
                cr.fill()
                pale = 0.30 * rgb[0] + 0.59 * rgb[1] + 0.11 * rgb[2] > 0.60
                cr.set_source_rgb(*(INK if not sign_rgb and pale else (1.0, 1.0, 1.0)))
                cr.move_to(PAD + 6 - _width(sign) / 2, base)
                cr.show_text(sign)
            else:
                _dot(cr, PAD + 6, mid, DOT, rgb)
            cr.set_source_rgb(*INK)
            cr.move_to(PAD + lead, base)
            cr.show_text(name)
            cells(texts, base, INK if mark or texts[0] != "idle" else DIM)
        y = top + self.ROW_H * len(self.rows) + 6
        cr.set_source_rgb(*DIM)
        for i, line in enumerate(self.foot):
            cr.move_to(PAD, y + i * (TEXT_H + LEAD) + ASCENT)
            cr.show_text(line)
        return surf


class Bubble(_Readout):
    """One upright line with a tail toward him, whichever edge he occupies."""

    def __init__(self, scale):
        super().__init__(scale)
        self.text = ""
        self.timer = ""
        self.tail = "bottom"
        self.tail_at = None
        self.dot = None                # (r, g, b) of the session it is about

    def set(self, text, timer="", dot=None):
        self.text, self.timer, self.dot = text or "", timer or "", dot

    @property
    def visible(self):
        return bool(self.text)

    def _build(self):
        return self._cached((self.text, self.timer, self.dot, self.scale, self.tail, self.tail_at),
                            self._render)

    def _render(self):
        px = self.scale
        tw, sw = _width(self.text), _width(self.timer)
        lead = DOT * 2 + GAP if self.dot else 0
        w = _round_up(PAD * 2 + INSET * 2 + lead + tw + (GAP + sw if self.timer else 0), px)
        h = _round_up(PAD * 2 + TEXT_H + SHADOW, px)
        tail = px * TAIL_ROWS
        side = self.tail
        horizontal = side in ("left", "right")
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, w + (tail if horizontal else 0),
                                  h + (0 if horizontal else tail))
        cr = cairo.Context(surf)
        cr.translate(tail if side == "left" else 0, tail if side == "top" else 0)
        _frame(cr, w, h, px, tail=False)
        length = h - SHADOW if horizontal else w
        at = max(RADIUS + 10, min(length - RADIUS - 10,
                 self.tail_at if self.tail_at is not None else length / 2))
        # Draw only the pointer in a local frame; the lettering stays upright.
        cr.save()
        if side == "bottom":
            cr.translate(at, h - SHADOW - 1)
        elif side == "top":
            cr.translate(at, 2)
            cr.rotate(math.pi)
        elif side == "left":
            cr.translate(INSET + 1, at)
            cr.rotate(math.pi / 2)
        else:
            cr.translate(w - INSET - 1, at)
            cr.rotate(-math.pi / 2)
        cr.move_to(-9, -1)
        cr.curve_to(-4, tail * 0.35, -2, tail * 0.75, 0, tail)
        cr.curve_to(2, tail * 0.6, 6, tail * 0.25, 10, -1)
        cr.set_source_rgb(*PAPER)
        cr.fill_preserve()
        cr.set_source_rgba(*EDGE, 0.55)
        cr.set_line_width(1)
        cr.stroke()
        cr.restore()
        cr.translate(INSET, 0)
        _font(cr)
        base = (h - SHADOW + ASCENT - DESCENT) / 2
        if self.dot:
            _dot(cr, PAD + DOT, (h - SHADOW) / 2, DOT, self.dot)
            cr.translate(lead, 0)
        cr.set_source_rgb(*INK)
        cr.move_to(PAD, base)
        cr.show_text(self.text)
        if self.timer:
            cr.set_source_rgb(*DIM)
            cr.move_to(PAD + tw + GAP, base)
            cr.show_text(self.timer)
        return surf


class Panel(_Readout):
    """The hover readout: label/value rows in the same frame, no tail.

    A row is either a `(label, value)` pair, optionally with a third truthy
    element meaning "draw this greyed out", or a `Meter`, which takes the full
    inner width.
    """

    def __init__(self, scale):
        super().__init__(scale)
        self.rows = []

    def set(self, rows):
        self.rows = list(rows)

    @property
    def visible(self):
        return bool(self.rows)

    def key(self):
        """What the panel currently shows, for the repaint check upstream.

        The ticking clocks live in here, so this has to be part of the draw key
        or the panel would only refresh when the creature happened to move.
        """
        return tuple(r.key() if isinstance(r, Meter) else tuple(map(str, r))
                     for r in self.rows)

    def _build(self):
        return self._cached((self.key(), self.scale), self._render)

    def _text_rows(self):
        return [r for r in self.rows if not isinstance(r, Meter)]

    def _render(self):
        px = self.scale
        row_h = TEXT_H + LEAD
        text_rows = self._text_rows()
        label_w = max((_width(str(r[0])) for r in text_rows), default=0)
        value_w = max((_width(str(r[1])) for r in text_rows), default=0)
        w = _round_up(PAD * 2 + INSET * 2 + label_w + GAP * 2 + value_w, px)
        w = max(w, _round_up(PAD * 2 + BAR_MIN, px))
        h = _round_up(PAD * 2 + row_h * len(self.rows) + SHADOW, px)
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
        cr = cairo.Context(surf)
        _frame(cr, w, h, px, tail=False)
        cr.translate(INSET, 0)
        _font(cr)
        for i, row in enumerate(self.rows):
            top = PAD + row_h * i
            if isinstance(row, Meter):
                _bar(cr, PAD, top + (row_h - BAR_H) / 2, w - PAD * 2 - INSET * 2, row)
                continue
            label, value = row[0], row[1]
            faded = len(row) > 2 and row[2]
            base = top + ASCENT
            cr.set_source_rgb(*DIM)
            cr.move_to(PAD, base)
            cr.show_text(str(label))
            cr.set_source_rgb(*(GHOST if faded else INK))
            cr.move_to(PAD + label_w + GAP * 2, base)
            cr.show_text(str(value))
        return surf
