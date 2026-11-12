# Phase 9 — Play: throwing him, and a ball

**Status:** steps 1–5 built. Optional step 6 pending.
**Depends on:** phase 8's full-screen overlay and border poses.

## What is built

1. `physics.py`: bodies with spin that bounce off the screen edges, slide and
   settle; round bodies roll. Fixed 1/120s steps, so a throw is the same at any
   frame rate; a stalled frame cannot teleport anything. The pointer's last 80ms
   give the release velocity, capped at 2600 px/s.
2. Throwing him (Whole border mode): let go mid-drag and he flies, spins, bounces
   with squash and dust, and settles upright on the floor. A still release is the
   old drop. Grabbing him mid-air catches him. Work arriving mid-flight waits for
   the landing; he cannot fall asleep in the air.
3. Reactions: a rough flight leaves him dizzy (swirl eyes, fading sway) for about
   2.6s, and work snaps him out of it. Thrown at a wall or the ceiling, he sticks
   where he hit it, at any speed, as long as it is the first thing he touches (after
   a floor bounce he tumbles on down); over 1800 px/s he sticks and is dizzy.
4. The ball (`toy.py`, right-click → Toys → Ball): clay, lit like him, squashes on
   hits and shows its spin. Drag and throw it; only the ball catches clicks.
   Remembered in prefs. A resting ball costs nothing.
5. Playing (`play.py`): he and the ball collide (he is three times heavier). When
   he is free he watches a moving ball, and after it has settled he may jog over
   and kick it away, then hop if it bounces well. A hard throw at him knocks him
   off his feet; at work he stands firm and does not chase.

## Remaining

6. Optional: more toys, him occasionally throwing the ball himself, sounds.

## Validation

`test_physics.py` (bounces, settling, frame-rate independence, the throw speed,
throwing him through the window, dizzy, wall catches, the ball through the
window) and `test_play.py` (collisions, play decisions, a full game through the
window: chase, kick, knock-over, standing firm at work).
