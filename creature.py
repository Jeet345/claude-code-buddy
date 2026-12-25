"""What he is doing and which frame that means: the state machine, with no GTK.

Modes, walks, jumps, falls, naps and border tricks. guy.py's window owns one and
calls `update(dt, now)`; what it looks like is vector.py's business.
"""

import math
import random
import time

import physics
import roam
import vector
import costume

PATROL_RANGE = 150    # px he will wander either side of home
PATROL_SPEED = 45     # px per second
BORDER_SPEED = 80     # px per second along walls and ceiling: a full lap in about a minute
GROUND_MARGIN = 6     # px between his feet and the bottom of the screen
EDGE_MARGIN = 4       # px of screen he will not walk into
PUFF_SECS = 0.36      # length of the burst that hides a costume change
LONG_TASK_SECS = 30   # after this long on one task he puts the chef hat on
STALE_SECS = 45       # no hook this long while "working" means the session is over
STROLL_CHANCE = 0.3   # of his idle walks, how many are strolls that leave home
STROLL_SECS = (8.0, 18.0)
SETTLE_SPEED = 120    # px/s he walks back on screen if work catches him mid-wrap
TRICK_CHANCE = 0.22  # occasional idle decisions become a border trick
SLIDE_SPEED = 180    # px/s, reached gradually while sliding down a wall
THROW_SPIN = 14.0    # rad/s, the most spin a throw can put on him
THROW_THUD = 350     # px/s into an edge before a hit squashes him and raises dust
CATCH_SECS = 0.18    # the swing from where he hit onto the wall
SPLAT_SPEED = 1800   # px/s into a wall: he still sticks, but dizzy
DIZZY_KNOCKS = 4000  # px/s of hard hits in one flight, summed, before he lands dizzy
DIZZY_SECS = 2.6
JOG_SPEED = 95       # px/s, going after the ball: keener than a stroll


class Creature:
    """Behaviour and animation state. Knows nothing about GTK.

    `mode` is the posture (idle / patrol / working / jump / sleep / wake) and
    `costume` is what he is dressed as while working. Keeping the two apart is
    what stops every new activity from adding a branch to the state machine.
    """

    def __init__(self, sprites, home_x, idle_secs, on_stale=None):
        self.sp = sprites
        self.on_stale = on_stale  # a working session that stopped answering
        self.x = float(home_x)
        self.home_x = float(home_x)
        self.y_off = 0.0          # px above the ground, supplied by the jump arc
        self.idle_secs = idle_secs
        self.facing = 1
        self.min_x, self.max_x = 0.0, float("inf")   # replaced by Deck.set_limits
        self.roam = "off"         # Deck's Roam setting: off / floor / border
        self.wrap_w = None        # window width; a stroll off one side enters the other
        self._stroll = False
        self.border = None
        self.border_s = None
        self.border_y = None
        self.angle = 0.0
        self._fall_speed = 0.0
        self._dropping = False
        self.flight = None        # a physics.Body while he is thrown
        self._catch = None        # (t, x, y, angle) while he swings onto a wall he hit
        self._target_x = None     # walk_to: where he is headed
        self.arrived = False      # and that he got there, until someone reads it
        self._knocks = 0.0        # how hard this flight has hit things, summed
        self.dizzy_until = 0.0
        self._join_border = False
        self.dragging = False
        self.roam_action = None
        self.roam_phase = ""
        self._roam_t = 0.0
        self.landings = 0
        self.impact = 0.0

        self.mode = "idle"
        self.costume = None
        self.may_cook = True          # not while he visibly writes or thinks
        self.anim = "idle"
        self.frame = 0
        self._frame_t = 0.0
        self._next_blink = time.time() + random.uniform(3, 7)
        self._next_decision = time.time() + random.uniform(4, 8)
        self._dir = 1
        self._cue = None           # one-shot animation, then fall into _cue_into
        self._cue_into = None
        self.sparkle = False
        self.puff_until = 0.0
        self.last_activity = time.time()
        self.working_since = 0.0

    # ---------------------------------------------------------------- helpers
    def _play(self, anim):
        if self.anim != anim:
            self.anim = anim
            self.frame = 0
            self._frame_t = 0.0

    def _work_anim(self):
        """Costume animation if we have art for it, plain busy loop otherwise."""
        if self.airborne:
            return "idle"
        if self.costume and self.sp.has(self.costume):
            return self.costume
        return "working"

    def set_limits(self, min_x, max_x):
        """Fence him in. Everything that can move him has to pass through here.

        Held in his own coordinates (centre of the body), so callers hand over the
        screen edges once and drag, patrol, restore-from-disk and monitor changes all
        obey the same fence.
        """
        self.min_x, self.max_x = min_x, max(min_x, max_x)
        self.home_x = self.clamp(self.home_x)
        self.x = self.clamp(self.x)

    def clamp(self, x):
        return min(max(x, self.min_x), self.max_x)

    def body_bbox(self, ground_y):
        """Unrotated drawing box; bbox encloses its rotated result."""
        cy = (self.border_y if self.border_y is not None
              else ground_y - self.sp.h / 2) - self.y_off
        return self.x - self.sp.w / 2, cy - self.sp.h / 2, self.sp.w, self.sp.h

    def bbox(self, ground_y):
        if self.border_y is None:
            return (int(self.x - self.sp.w / 2), int(ground_y - self.sp.h - self.y_off),
                    self.sp.w, self.sp.h)
        x, y, w, h = self.body_bbox(ground_y)
        rw = abs(math.cos(self.angle)) * w + abs(math.sin(self.angle)) * h
        rh = abs(math.sin(self.angle)) * w + abs(math.cos(self.angle)) * h
        left, top = math.floor(x + w / 2 - rw / 2), math.floor(y + h / 2 - rh / 2)
        return left, top, math.ceil(x + w / 2 + rw / 2) - left, math.ceil(y + h / 2 + rh / 2) - top

    def pose_on_border(self):
        self.x, self.border_y, self.angle, _edge = self.border.pose(self.border_s)

    @property
    def falling(self):
        """In the air for any reason: dropping off the border or thrown."""
        return self.airborne

    @property
    def airborne(self):
        return self._dropping or self.flight is not None or self._catch is not None

    def throw(self, vx, vy):
        """Let go of him moving: he flies, spins, bounces off the screen edges
        and lands on the floor (`physics`)."""
        self.dragging = False
        self.border_s = None
        self._stroll = self._join_border = False
        self._knocks = 0.0
        self.dizzy_until = 0.0
        self._target_x = None
        if self.mode == "patrol":
            self.mode = "idle"
            self._play("idle")
        self.flight = physics.Body(
            self.x, self.border_y, self.sp.w / 2, self.sp.h / 2, vx, vy,
            spin=max(-THROW_SPIN, min(THROW_SPIN, vx * 0.006)), angle=self.angle,
            restitution=0.42, friction=0.45)

    @property
    def dizzy(self):
        """0..1, how dizzy he still is: 1 just after landing, 0 once it wears off."""
        left = self.dizzy_until - time.time()
        return max(0.0, min(1.0, left / DIZZY_SECS))

    def _update_flight(self, dt, now):
        world = physics.World(EDGE_MARGIN, GROUND_MARGIN, self.wrap_w - EDGE_MARGIN,
                              self.border.height - GROUND_MARGIN)
        b = self.flight
        hits = world.step(b, dt)
        self.x, self.border_y, self.angle = b.x, b.y, b.angle
        self.facing = 1 if b.vx >= 0 else -1
        untouched = not self._knocks
        hard = max((speed for _edge, speed in hits), default=0.0)
        if hard > THROW_THUD:
            self.landings += 1          # the rig squashes and kicks up dust
            self.impact = min(1.0, hard / 1600)
        self._knocks += sum(speed for _edge, speed in hits if speed > THROW_THUD)
        if any(edge == "floor" for edge, _speed in hits):
            self._knocks += 1           # a floor bounce rules out a later wall catch
        # Thrown at a wall or the ceiling, he sticks where he lands, however hard
        # - that is where you threw him. Only the first thing he touches: once
        # he has bounced off the floor he tumbles on down to it.
        walls = [edge for edge, _speed in hits if edge != "floor"]
        if walls and untouched and self.roam == "border" and self.can_roam:
            self.flight = None
            self.border_s = self.border.nearest(self.x, self.border_y)
            self._catch = (0.0, self.x, self.border_y, self.angle)
            if hard > SPLAT_SPEED:
                self.dizzy_until = now + DIZZY_SECS     # stuck, and seeing stars
            return
        if b.resting:
            self.flight = None
            self.border_y = None
            self.angle = 0.0
            self.x = self.home_x = self.clamp(self.x)
            if self._knocks > DIZZY_KNOCKS:
                self.dizzy_until = now + DIZZY_SECS
                print(f"dizzy after {self._knocks:.0f} px/s of knocks", flush=True)
            if self.mode == "working":
                self.puff_until = time.time() + PUFF_SECS
                self._play(self._work_anim())

    def _update_catch(self, dt):
        """Swing from where he hit onto the border pose, rather than snap to it."""
        t, x0, y0, a0 = self._catch
        t = min(1.0, t + dt / CATCH_SECS)
        x1, y1, a1, _edge = self.border.pose(self.border_s)
        k = 1 - (1 - t) ** 3
        turn = (a1 - a0 + math.pi) % (2 * math.pi) - math.pi
        self.x, self.border_y = x0 + (x1 - x0) * k, y0 + (y1 - y0) * k
        self.angle = a0 + turn * k
        hw, hh = self.rotated_half()     # turning, his corners swing out: keep them on screen
        self.x = min(max(self.x, hw + EDGE_MARGIN), self.wrap_w - hw - EDGE_MARGIN)
        self.border_y = min(max(self.border_y, hh + GROUND_MARGIN),
                            self.border.height - hh - GROUND_MARGIN)
        self._catch = (t, x0, y0, a0)
        if t >= 1.0:
            self._catch = None
            self.pose_on_border()
            self.landings += 1
            self.impact = 0.25

    @property
    def trick_t(self):
        """Seconds into the current trick's phase."""
        return self._roam_t

    def rotated_half(self):
        """Half his width and height on screen at the current angle."""
        cos, sin = abs(math.cos(self.angle)), abs(math.sin(self.angle))
        return (cos * self.sp.w + sin * self.sp.h) / 2, (sin * self.sp.w + cos * self.sp.h) / 2

    def set_roam(self, roam):
        """Leave the border for the floor; with roaming off, at once."""
        self.return_to_floor()
        self._join_border = False
        self.roam = roam
        if roam == "off":
            self.border_y = None
            self.angle = 0.0
            self._dropping = False

    def set_border(self, border):
        """A new screen size or body size: keep his place on the border by edge
        and fraction, or keep a fall going from where it now is."""
        old, self.border = self.border, border
        if old and self.border_s is not None:
            self.border_s = border.distance(*old.location(self.border_s))
            self.pose_on_border()
        elif self._dropping:
            self.border_y = min(self.border_y, border.bottom)
            self._fall_start_y = self._fall_y = self.border_y
            self._fall_angle = self.angle

    def grab(self, free):
        """Picked up by the pointer. `free` lifts him off the border altogether,
        so he can be carried in both axes."""
        self.cancel_roam_action()
        self._join_border = self._stroll = False
        if self.mode == "patrol":
            self.set_mode("idle")
        if free:
            self.dragging = True
            self.border_s = None
            self._dropping = False
            self.flight = self._catch = None          # caught in mid-air
            self._target_x = None
            self.y_off = 0.0

    def release(self, stick):
        """Let go at the current x / border_y: onto the nearest edge when that is
        within `stick` px, otherwise he falls to the floor from where he was."""
        self.dragging = False
        d = self.border.nearest(self.x, self.border_y)
        px, py, _a, _edge = self.border.pose(d)
        if math.hypot(px - self.x, py - self.border_y) <= stick:
            self.border_s = d
            self.pose_on_border()
        else:
            self.return_to_floor()

    def return_to_floor(self):
        """Release the border without teleporting or losing a work event."""
        self.cancel_roam_action()
        if self.border_y is None or self.airborne or self.dragging:
            return
        self.border_s = None
        self._stroll = False
        self._dropping = True
        self._fall_speed = 0.0
        self.angle = (self.angle + math.pi) % (2 * math.pi) - math.pi
        self._fall_angle = self.angle
        self._fall_start_y = self.border_y
        self._fall_y = self.border_y

    def _update_border(self, dt):
        if self.mode != "patrol":
            self._join_border = False
        if self.border_s is not None and (self.roam != "border" or not self.can_roam):
            self.return_to_floor()
        if self._dropping:
            self._fall_speed += 1800 * dt
            self._fall_y = min(self.border.bottom, self._fall_y + self._fall_speed * dt)
            distance = self.border.bottom - self._fall_start_y
            progress = (min(1.0, max(0.0, (self._fall_y - self._fall_start_y) / distance))
                        if distance > 1e-6 else 1.0)
            self.angle = self._fall_angle * (1.0 - progress) ** 2
            self.x += max(-SETTLE_SPEED * dt, min(SETTLE_SPEED * dt, self.clamp(self.x) - self.x))
            half = (abs(math.cos(self.angle)) * self.sp.w
                    + abs(math.sin(self.angle)) * self.sp.h) / 2 + EDGE_MARGIN
            self.x = min(max(self.x, half), self.wrap_w - half)
            half_h = (abs(math.sin(self.angle)) * self.sp.w
                      + abs(math.cos(self.angle)) * self.sp.h) / 2 + GROUND_MARGIN
            self.border_y = max(half_h, min(self.border.height - half_h, self._fall_y))
            if progress >= 1.0:
                self.border_y = None
                self.angle = 0.0
                self._dropping = False
                self.home_x = self.clamp(self.x)
                self.puff_until = time.time() + PUFF_SECS if self.mode == "working" else 0.0
                if distance > self.sp.h / 4:
                    self.landings += 1
                    self.impact = min(1.0, self._fall_speed / 1000)
                if self.mode == "working":
                    self._play(self._work_anim())

    @property
    def on_wall(self):
        """On the border, but neither standing on the floor nor hanging from the
        ceiling - the two places a nap makes sense."""
        return self.border_s is not None and -0.98 < math.cos(self.angle) < 0.9

    @property
    def hanging_sleep(self):
        return (self.mode == "sleep" and self.border_s is not None
                and math.cos(self.angle) < -0.98)

    def available_tricks(self):
        if (self.roam != "border" or not self.border or self.dragging or self.airborne
                or self.roam_action or self.mode not in ("idle", "patrol")):
            return ()
        if self.border_y is None or (self.border_s is not None and abs(self.angle) < 0.02):
            return ("peek",)
        if self.border_s is not None and math.cos(self.angle) < -0.999:
            return ("drop",)
        if self.border_s is not None and abs(math.cos(self.angle)) < 0.02:
            return ("slide",)
        return ()

    def cancel_roam_action(self):
        self.roam_action = None
        self.roam_phase = ""

    def start_roam_action(self, action, now):
        if action not in self.available_tricks():
            return False
        self.mode = "idle"
        self._stroll = self._join_border = False
        self.roam_action, self.roam_phase = action, "prepare"
        self._roam_t = 0.0
        self._play("idle")
        if action == "peek":
            self.border_s = self.border_y = None
            self.angle = 0.0
            self._peek_side = -1 if self.x <= self.wrap_w / 2 else 1
            self.facing = self._peek_side
            self.roam_phase = "approach"
            self._play("patrol")
        elif action == "slide":
            self._slide_dir = -1 if math.sin(self.angle) < 0 else 1
            target = (self.border.horizontal - min(30, self.border.horizontal / 2)
                      if self._slide_dir < 0 else min(30, self.border.horizontal / 2))
            self._slide_left = ((target - self.border_s) * self._slide_dir) % self.border.length
            self._slide_speed = 0.0
            self.facing = self._slide_dir
        return True

    def _finish_roam_action(self, now):
        self.cancel_roam_action()
        self._next_decision = now + random.uniform(8, 15)
        self._play("idle")

    def _update_roam_action(self, dt, now):
        self._advance(dt)
        self._roam_t += dt
        if self.roam_action == "peek":
            if self.roam_phase == "hold":
                if self._roam_t >= 2.2:
                    self.roam_phase = "return"
                    self._play("patrol")
                return
            target = (0.0 if self._peek_side < 0 else self.wrap_w)
            if self.roam_phase == "return":
                target = self.min_x if self._peek_side < 0 else self.max_x
            delta = target - self.x
            self.x += math.copysign(min(abs(delta), PATROL_SPEED * dt), delta)
            if abs(self.x - target) < 1e-6:
                if self.roam_phase == "approach":
                    self.roam_phase = "hold"
                    self._roam_t = 0.0
                    self.facing = -self._peek_side
                    self._play("idle")
                else:
                    self._finish_roam_action(now)
        elif self.roam_action == "slide":
            self._slide_speed = min(SLIDE_SPEED, self._slide_speed + 220 * dt)
            step = min(self._slide_left, self._slide_speed * dt)
            self._slide_left -= step
            self.border_s = (self.border_s + self._slide_dir * step) % self.border.length
            self.pose_on_border()
            if self._slide_left < 1e-6:
                self.home_x = self.clamp(self.x)
                self.landings += 1
                self.impact = 0.3
                self._finish_roam_action(now)
        elif self.roam_action == "drop" and self._roam_t >= 0.4:
            self._finish_roam_action(now)
            self.return_to_floor()

    @property
    def can_roam(self):
        if self.mode in ("idle", "patrol", "sleep"):
            return True
        return (self.mode in ("cue", "wake")
                and (self._cue_into or self._cue or "idle") in ("idle", "patrol", "sleep"))

    @property
    def border_velocity(self):
        if self.border_s is not None:
            return self._dir * BORDER_SPEED if self.mode == "patrol" else 0.0
        return None

    # ------------------------------------------------------------ transitions
    def set_costume(self, costume, now=None):
        """Swap outfits behind a puff of smoke, like the hat popping on in the video."""
        if costume == self.costume:
            return
        print(f"costume {self.costume} -> {costume}", flush=True)
        self.costume = costume
        self.puff_until = (now or time.time()) + PUFF_SECS
        if self.mode == "working":
            self._play(self._work_anim())

    def set_mode(self, mode, duration=0.0):
        """External trigger (hook or demo script)."""
        if mode == self.mode and mode != "jump":
            return
        if self.mode == "sleep" and mode != "sleep":
            self._wake_into(mode)
            return
        if self.mode == "wake" and mode != "sleep":
            self._cue_into = mode      # let the stretch finish, then land in the new mode
            return
        self._enter(mode, duration)

    def _enter(self, mode, duration=0.0):
        self._target_x = None
        if mode != "idle":
            self.cancel_roam_action()
            self.dizzy_until = 0.0      # anything that needs him snaps him out of it
        if mode in ("working", "jump", "error"):
            self.return_to_floor()
        if mode != self.mode:
            print(f"mode {self.mode} -> {mode}"
                  + (f" (costume {self.costume})" if self.costume else ""), flush=True)
        self.mode = mode
        self._cue = None
        if mode != "jump":
            # Only a finished jump used to clear this, so a session that ended
            # mid-hop left him sparkling on an empty stage.
            self.sparkle = False
        if mode == "jump":
            self._start_jump(duration)
        elif mode == "working":
            self.working_since = time.time()
            self._play(self._work_anim())
        elif mode == "sleep":
            self.costume = None
            self._play("sleep")
        elif mode == "error":
            # Costume off: the outfit says what he is doing, and he is not doing
            # it any more. The badge is what names the failure.
            self.costume = None
            self._play("error")
        else:
            self.costume = None
            self._play("idle")

    def _wake_into(self, mode):
        self.mode = "wake"
        self._cue_into = mode
        self._play("wake")

    @property
    def slumped(self):
        """Is he in the error posture, *or* about to fall back into it.

        A failure makes him wave and slump at once, so for the length of the
        wave the slump is parked in `_cue` and `self.mode` says `cue`. Anything
        asking "is he showing a failure" has to ask this and not `mode`, or it
        gets the wrong answer for exactly the half-second after a failure.
        """
        return "error" in (self.mode, self._cue, self._cue_into)

    def leave_error(self):
        """Stop being slumped, including a slump queued behind a one-shot.

        A failure makes him wave *and* slump: the wave is a cue, so `error` is
        parked in `_cue` until the wave finishes. Clicking during those few
        frames used to clear the badge and then drop him back into the slump
        with nothing left to clear it.
        """
        if self._cue == "error":
            self._cue = None
        if self._cue_into == "error":
            self._cue_into = None
        if self.mode == "error":
            self._enter("idle")

    def cue(self, anim):
        """Play a one-shot over the top of whatever he is doing, then go back."""
        if self.mode in ("jump", "sleep", "wake"):
            return
        self.cancel_roam_action()
        if self.mode != "cue":
            # A cue raised during a cue must not park "cue" as the mode to
            # return to. It did, and `_enter("cue")` is a mode nothing drives:
            # he kept the idle frames but stopped blinking, stopped patrolling
            # and never fell asleep again. Two clicks in a row was enough.
            self._cue = self.mode
        self.mode = "cue"
        self._play(anim)

    @property
    def jump_phase(self):
        """"crouch" / "air" / "land" mid-jump, else "". The rig reads it for the
        anticipation squash, the landing dust and the confetti."""
        return getattr(self, "_jump_phase", "") if self.mode == "jump" else ""

    def _start_jump(self, duration):
        """Hop count scales with how long the task took (PLAN.md 11.2)."""
        if duration > 30:
            heights, self.sparkle = [46, 30, 18], True
        elif duration > 5:
            heights, self.sparkle = [38, 22], False
        else:
            heights, self.sparkle = [30], False
        self._hops = heights
        self._hop_i = 0
        self._jump_t = 0.0
        self._jump_phase = "crouch"
        self._play("jump")

    # ------------------------------------------------------------------ tick
    def update(self, dt, now):
        if self.dragging:
            self._advance(dt)
            return
        if self.flight is not None:
            self._advance(dt)
            self._update_flight(dt, now)
            return
        if self._catch is not None:
            self._advance(dt)
            self._update_catch(dt)
            return
        if self.roam_action:
            self._update_roam_action(dt, now)
        elif self.mode == "jump":
            self._update_jump(dt)
        elif self.mode in ("wake", "cue"):
            self._update_oneshot(dt)
        elif self.mode == "patrol":
            self._update_patrol(dt, now)
        elif self.mode == "idle":
            self._update_idle(dt, now)
        else:
            self._advance(dt)
        self._update_border(dt)
        self._settle(dt)

        # Working is a state we only ever hear about second hand, so it needs a
        # timeout. Claude Code refreshes it on every PreToolUse; a long silence means
        # the session ended without a Stop we saw - crashed, killed, or the terminal
        # closed. Without this he keeps cooking at an empty stove.
        if self.mode == "working" and now - self.last_activity > STALE_SECS:
            print(f"working went stale after {now - self.last_activity:.0f}s", flush=True)
            # Phase 3: this is a crash, not a finish. There is no hook for a
            # terminal that was closed mid-tool - the only evidence is silence,
            # so he slumps and lets the daemon raise the alert for it.
            self._enter("error")
            if self.on_stale:
                self.on_stale()

        # A task that drags on earns the chef hat, per the reference video.
        if (self.mode == "working" and self.costume in (None, "working")
                and self.may_cook and now - self.working_since > LONG_TASK_SECS):
            self.set_costume("cook", now)

        # Fall asleep when nothing has poked him for a while.
        if (self.mode in ("idle", "patrol") and now - self.last_activity > self.idle_secs
                and not self.roam_action and not self.airborne and not self.dragging):
            if self.on_wall:
                # nobody naps sideways: slide down first, or let go and drop
                if not self.start_roam_action("slide", now):
                    self.return_to_floor()
            else:
                self._enter("sleep")

    def _advance(self, dt):
        """Step the current animation; returns True when a one-shot finishes."""
        spec = self.sp[self.anim]
        self._frame_t += dt
        step = 1.0 / spec["fps"]
        done = False
        while self._frame_t >= step:
            self._frame_t -= step
            self.frame += 1
            if self.frame >= spec["count"]:
                if spec["loop"]:
                    self.frame = 0
                else:
                    self.frame = spec["count"] - 1
                    done = True
        return done

    def _update_oneshot(self, dt):
        """`wake` and clicked-on cues both end by dropping into a normal mode."""
        if not self._advance(dt):
            return
        nxt, self._cue_into, self._cue = (
            self._cue_into or self._cue or "idle", None, None,
        )
        self._enter(nxt)

    def _update_idle(self, dt, now):
        if self.airborne or self.dizzy_until > now:
            self._advance(dt)       # too dizzy to wander off anywhere
            return
        if self.anim == "blink" and self._advance(dt):
            self._play("idle")
            return
        if self.anim != "blink":
            self._advance(dt)
        if now > self._next_blink and self.anim == "idle":
            self._play("blink")
            self._next_blink = now + random.uniform(3, 7)
        elif now > self._next_decision:
            self._next_decision = now + random.uniform(5, 10)
            choices = self.available_tricks()
            if choices == ("peek",) and min(self.x, self.wrap_w - self.x) > self.sp.w * 2:
                choices = ()
            if choices and random.random() < TRICK_CHANCE:
                self.start_roam_action(choices[0], now)
                return
            if random.random() < 0.6:
                if self.roam != "off" and random.random() < STROLL_CHANCE:
                    self.start_patrol(now, random.uniform(*STROLL_SECS), stroll=True)
                else:
                    self.start_patrol(now, random.uniform(1.5, 4.0))

    def start_patrol(self, now, secs, direction=None, stroll=False):
        if self.dragging or self.airborne:
            return
        if not stroll and self.border_s is None and abs(self.x - self.home_x) > PATROL_RANGE:
            self.walk_to(self.home_x, now)      # he was called away: home first, and on foot
            return
        self.cancel_roam_action()
        self._target_x = None
        self.mode = "patrol"
        self._stroll = stroll and bool(self.wrap_w)
        self._dir = direction or random.choice((-1, 1))
        self.facing = self._dir
        self._patrol_until = now + secs
        self._play("patrol")
        if self.roam == "border" and self.border and not self.airborne:
            if self.border_s is not None or self._stroll:
                if self.border_s is None:
                    distance = self.border.floor_distance(self.x)
                    target = self.border.pose(distance)[0]
                    if abs(target - self.x) > 1:
                        self._join_border = True
                    else:
                        self.border_s = distance
                if self.border_s is not None:
                    self.pose_on_border()

    def walk_to(self, x, now):
        """Jog to x along the floor (to the ball, say), then stand there and set
        `arrived`. Only from standing on the floor; the target can move on the way."""
        if self.mode not in ("idle", "patrol") or self.airborne or self.dragging:
            return False
        if self.border_s is not None:
            if abs(self.angle) > 0.02:
                return False             # on a wall or the ceiling: not from there
            self.border_s = self.border_y = None   # the floor straight is plain floor
            self.angle = 0.0
        self.cancel_roam_action()
        self._stroll = self._join_border = False
        self._target_x = self.clamp(x)
        self.arrived = False
        if self.mode != "patrol":
            self.mode = "patrol"
            self._play("patrol")
        self._patrol_until = now + max(15.0, abs(self._target_x - self.x) / JOG_SPEED + 2.0)
        return True

    def _update_walk_to(self, dt, now):
        delta = self._target_x - self.x
        self.facing = self._dir = 1 if delta >= 0 else -1
        self.x += math.copysign(min(abs(delta), JOG_SPEED * dt), delta)
        if abs(self._target_x - self.x) < 0.5 or now > self._patrol_until:
            self._target_x = None
            self.arrived = abs(delta) <= JOG_SPEED * dt + 0.5
            self.mode = "idle"
            self._next_decision = now + random.uniform(4, 9)
            self._play("idle")

    def _update_patrol(self, dt, now):
        self._advance(dt)
        if self._target_x is not None:
            self._update_walk_to(dt, now)
            return
        if self._join_border and self.roam == "border" and self.border:
            distance = self.border.floor_distance(self.x)
            target = self.border.pose(distance)[0]
            delta = target - self.x
            self.x += math.copysign(min(abs(delta), PATROL_SPEED * dt), delta)
            self.facing = 1 if delta >= 0 else -1
            if abs(target - self.x) < 0.01:
                self._join_border = False
                self.border_s = distance
                self.pose_on_border()
            return
        if self.border_s is not None:
            self.border_s = (self.border_s + self._dir * BORDER_SPEED * dt) % self.border.length
            self.pose_on_border()
            self.facing = self._dir
            if now > self._patrol_until:
                self._stroll = False
                self.mode = "idle"
                self._next_decision = now + random.uniform(4, 9)
                self._play("idle")
            return
        if self._stroll:
            self._update_stroll(dt, now)
            return
        # He turns at whichever comes first, the edge of his patch or the edge of
        # the screen, so a home position near a corner shortens the walk instead of
        # marching him off the display.
        left = max(self.home_x - PATROL_RANGE, self.min_x)
        right = min(self.home_x + PATROL_RANGE, self.max_x)
        self.x += self._dir * PATROL_SPEED * dt
        if self.x < left:
            self.x, self._dir = left, 1
        elif self.x > right:
            self.x, self._dir = right, -1
        self.facing = self._dir
        if now > self._patrol_until:
            self.mode = "idle"
            self.facing = 1
            self._next_decision = now + random.uniform(4, 9)
            self._play("idle")

    def _update_stroll(self, dt, now):
        """A long walk that ignores home: off one side of the screen, in the other.

        x stays in [0, wrap_w) and the window draws a second copy of him on the
        far side while he straddles the edge (`ghost_dx`), so the crossing is
        one continuous body and not a jump. Time running out mid-crossing does
        not stop him there: he walks on until all of him is back on screen.
        """
        self.x = (self.x + self._dir * PATROL_SPEED * dt) % self.wrap_w
        self.facing = self._dir
        if now > self._patrol_until and self.min_x <= self.x <= self.max_x:
            self._stroll = False
            self.home_x = self.x        # wherever he wandered to is home now
            self.mode = "idle"
            self.facing = 1
            self._next_decision = now + random.uniform(4, 9)
            self._play("idle")

    def ghost_dx(self):
        """Offset of the second copy of him while he straddles a screen edge, or 0."""
        if not self.wrap_w or self.border_y is not None or self.roam == "border":
            return 0
        half = self.sp.w / 2
        if self.x + half > self.wrap_w:
            return -self.wrap_w
        if self.x - half < 0:
            return self.wrap_w
        return 0

    def _settle(self, dt):
        """Anything that stopped a stroll mid-crossing leaves him half off screen;
        walk him the rest of the way in rather than snapping him there."""
        if (self.roam_action == "peek" or self.border_y is not None
                or (self.mode == "patrol" and self._stroll)):
            return
        if self.mode != "patrol":
            self._stroll = False
        target = self.clamp(self.x)
        if self.x != target and self.wrap_w:
            # the short way: off the right edge he is nearer the left one
            d = target - self.x
            if abs(d) > self.wrap_w / 2:
                d -= math.copysign(self.wrap_w, d)
            step = math.copysign(min(abs(d), SETTLE_SPEED * dt), d)
            self.x = (self.x + step) % self.wrap_w
            if abs(d) <= SETTLE_SPEED * dt:
                self.x = target

    def _update_jump(self, dt):
        """Pose frames come from the atlas; the vertical travel is computed here."""
        self._jump_t += dt
        air = 0.40
        if self._jump_phase == "crouch":
            self.frame = 0
            if self._jump_t >= 0.14:
                self._jump_phase, self._jump_t = "air", 0.0
        elif self._jump_phase == "air":
            t = self._jump_t / air
            h = self._hops[self._hop_i]
            self.y_off = h * math.sin(math.pi * min(t, 1.0))
            self.frame = 1 if t < 0.25 else (2 if t < 0.6 else 3)
            if self._jump_t >= air:
                self.y_off = 0.0
                self._jump_phase, self._jump_t = "land", 0.0
        else:  # land
            self.frame = 4
            if self._jump_t >= 0.10:
                self._hop_i += 1
                self._jump_t = 0.0
                if self._hop_i >= len(self._hops):
                    self.sparkle = False
                    # Through _enter, not a bare assignment: landing has to take the
                    # costume off too, or the next task starts in last task's outfit.
                    self._enter("idle")
                else:
                    self._jump_phase = "air"

    # ------------------------------------------------------------------ frames

    @property
    def frame_phase(self):
        """Where we are in the animation loop, in frames, with the fraction.

        `frame` on its own is a flipbook index, which is all a sprite needed.
        Props are interpolated between their keyframes now, so they also need
        how far through the current frame we are.
        """
        spec = self.sp[self.anim]
        return self.frame + min(1.0, self._frame_t * spec["fps"])

    def attachment_specs(self):
        """(prop_key, cell_x, cell_y, z, rotation) for the vector renderer.

        The anchors in COSTUMES are keyframes, not stops: they are sampled
        along a spline at the continuous phase so a prop travels between them
        instead of teleporting, and each prop leans into its own motion.
        """
        spec = self.sp[self.anim]
        phase = self.frame_phase
        out = []
        for name, info in spec["attach"].items():
            anchors = info["anchors"]
            pos = vector.sample_anchors(anchors, phase)
            if pos is None:
                continue
            key = vector.prop_key(name, self.frame)
            if key is None:
                continue
            size = vector.prop_size(key)
            ax, ay = pos
            rot = vector.prop_rotation(name, anchors, phase)
            if self.facing < 0:
                ax = self.sp.grid_w - ax - (size[0] if size else 0)
                rot = -rot
            out.append((key, ax, ay, info["z"], rot))
        return out
