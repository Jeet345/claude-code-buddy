#!/usr/bin/env python3
"""He must not say things that are not so.

    python3 test_truth.py

Each of these was a real one: a build over 45 seconds "stopped answering", a
failed step got a cheerful wave, and one bad frame froze him for good.
"""

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

os.environ["DECK_GUY_HOME"] = tempfile.mkdtemp(prefix="deckguy-truth-")
os.environ.setdefault("GDK_BACKEND", "x11")
sys.path.insert(0, str(Path(__file__).parent))

import guy  # noqa: E402
from gi.repository import GLib  # noqa: E402
import sessions as S  # noqa: E402

FAILED = []
PASSED = 0
# his own files, not the ones of the buddy that lives in this folder
guy.POS, guy.PREFS = S.ROOT / "pos.json", S.ROOT / "prefs.json"


def ok(label, cond, detail=""):
    global PASSED
    if cond:
        PASSED += 1
    else:
        FAILED.append(f"{label} {detail}".rstrip())


def check(label, got, want):
    ok(label, got == want, f"\n     got  {got!r}\n     want {want!r}")


def write(sid, **kw):
    now = time.time()
    doc = dict(source="mod", session_id=sid, state="working", phase="tool", tool="Bash",
               input={"command": "make"}, cwd="/w/api", ts=now, prompt_ts=now,
               session_started=now, heartbeat=now, alert="", alert_msg="")
    doc.update(kw)
    (S.SESSIONS_DIR / f"{sid}.json").write_text(json.dumps(doc))


S.SESSIONS_DIR.mkdir(parents=True, exist_ok=True)

if not (os.environ.get("DISPLAY") or os.environ.get("BROADWAY_DISPLAY")):
    print("no display: skipping the window half")
else:
    def deck():
        d = guy.Deck(guy.argparse.Namespace(demo=False, scale=3, height=400, idle_secs=300,
                                            no_shape=True, no_log=True))
        d.bridge and d.bridge.stop()
        d.hide()
        d.alerts.toast = d.alerts.sound = False
        return d

    # -------------------------------------------------- 1. a long step is not dead
    write("a")
    d = deck()
    c = d.creature
    d.on_sessions(d.store)
    now = time.time()
    for s in range(0, 300, 5):
        if s % 15 == 0:
            write("a", ts=now, heartbeat=now + s)
            d.store.reload(False)
        d.hear_heartbeat(now + s)
        c.update(0.03, now + s)
    ok("five minutes of one build is still work", c.mode == "working", c.mode)
    for s in range(300, 360, 5):
        d.hear_heartbeat(now + s)
        c.update(0.03, now + s)
    ok("but real silence is noticed", c.slumped or c.mode == "error", c.mode)

    # a suspended laptop: every heartbeat is hours old, and nobody has died
    write("a", heartbeat=time.time() - 9000)
    d.store._last_reap = time.time() - 9000
    d.store._reap_tick()
    ok("waking from suspend does not bury a live session", "a" in d.store.sessions)
    d.store._grace_until = 0
    d.store._reap_tick()
    ok("a session that never beats again is buried after all", "a" not in d.store.sessions)

    # The frame after a resume comes before the reaper's next look, and so may
    # another session's beat. Neither may take the night for a crash.
    for f in S.SESSIONS_DIR.glob("*.json"):
        f.unlink()
    write("a")
    d = deck()
    c = d.creature
    d.on_sessions(d.store)
    slept = time.time() - 9000
    write("a", ts=slept, heartbeat=slept)
    d.store.sessions["a"].heartbeat = c.last_activity = slept
    d.store._clock_gap = getattr(d.store, "_clock_gap", 0) - 9000
    d.hear_heartbeat(time.time())
    c.update(0.03, time.time())
    check("the first frame after a suspend raises no alarm", (c.mode, d.alerts.pending()), ("working", []))
    d.store._grace_until = 0
    d.store._clock_gap = getattr(d.store, "_clock_gap", 0) - 9000
    d.store.reload(True)
    ok("nor does the first beat of a neighbour bury him", "a" in d.store.sessions and not d.store.lost)

    # Only a session that is working can go silent. One that finished long ago
    # and is shown because the busy one stopped has nothing to answer.
    for f in S.SESSIONS_DIR.glob("*.json"):
        f.unlink()
    now = time.time()
    write("busy", ts=now)
    write("done", state="jump", ts=now - 100, prompt_ts=now - 200)
    d = deck()
    c = d.creature
    d.on_sessions(d.store)
    check("he shows the busy one", (d.store.featured().id, c.mode), ("busy", "working"))
    write("busy", state="idle", ts=now)
    d.store.reload(True)
    check("then the finished one, out of his work clothes", (d.store.featured().id, c.mode), ("done", "idle"))
    c.last_activity = now - 100
    d.dress("read")
    check("dressed from the menu he works", c.mode, "working")
    for s in (0, 10, 50):
        d.hear_heartbeat(now + s)
        c.update(0.03, now + s)
    check("and changes back without calling anybody dead", (c.mode, d.alerts.pending()), ("idle", []))

    # A wide screen takes longer to cross than the old fixed fifteen seconds.
    c.mode, c.border_s, c.border_y, c.angle = "idle", None, None, 0.0
    c.set_limits(0, 5000)
    c.x = 100.0
    ok("he sets off across it", c.walk_to(2500, now))
    for i in range(600):
        if c.mode == "patrol":
            c._update_patrol(0.05, now + i * 0.05)
    ok("and gets there", c.arrived and abs(c.x - 2500) < 1, c.x)

    # ------------------------------------------------------ 2. failure, not a party
    d = deck()
    c = d.creature
    now = time.time()
    c.last_activity = now
    d.alerts.local("tool_failed", "Bash failed", now)
    d.on_alerts(now)
    d.update_face(now)
    ok("a failed step does not wave", c.anim != "wave", c.anim)
    check("it winces", c.expression, "wince")
    d.update_face(now + 5)
    ok("and gets over it", c.expression != "wince", c.expression)
    d.alerts.clear_local()
    d.alerts.local("permission_prompt", "needs you", now)
    d.on_alerts(now + 6)
    check("a prompt still waves you over", c.anim, "wave")

    # ------------------------------------------------- 3. he survives a bad frame
    d = deck()
    real = d.update_readout

    def broken(now):
        raise RuntimeError("a bad frame")

    d.update_readout = broken
    d._hz = guy.STUMBLE_HZ
    ok("a frame that raises keeps its timer", d.tick() is True)
    d.update_readout = real
    ok("and the next good one picks its own rate", d.tick() is False and d._hz != guy.STUMBLE_HZ)
    GLib.source_remove(d._tick_id)
    paint, d._paint = d._paint, broken
    ok("a drawing that raises is contained", d.on_draw(None, None) is False)
    d._paint = paint

    # ------------------------------------------ 4. hidden costs next to nothing
    d = deck()
    d.poll_fullscreen = lambda now: None
    d._fullscreen_app = True
    moved = []
    d.creature.update = lambda dt, now: moved.append(now)
    check("behind a full-screen app he barely ticks", d._frame(), guy.HIDDEN_HZ)
    check("and does not animate", moved, [])
    now = time.time()
    d.alerts.local("permission_prompt", "needs you", now)
    seen = []
    d.on_alerts = lambda now: seen.append(now)
    d._frame()
    ok("but alerts are still looked at", len(seen) == 1)
    d._fullscreen_app = False
    d.creature.mode = "working"
    d.creature.roam_action = None
    ok("back in view he moves again", d._frame() != guy.HIDDEN_HZ and moved)

# ------------------------------------------------- 5. nothing here can answer
import bubble  # noqa: E402
ok("no approval state, no card", not hasattr(guy.Deck, "answer_card") and not hasattr(bubble, "Card"))

# --------------------------------------------------------- 6. whose pid is that
ok("this test is not the buddy", not guy.is_buddy(os.getpid()))
ok("nor is a pid nobody has", not guy.is_buddy(2 ** 22 + 1))
ok("nor is rubbish", not guy.is_buddy("x"))
fake = Path(os.environ["DECK_GUY_HOME"]) / "guy.py"
fake.write_text("import time; print('up', flush=True); time.sleep(30)")
proc = subprocess.Popen([sys.executable, str(fake)], stdout=subprocess.PIPE)
proc.stdout.readline()
ok("a process running guy.py is", guy.is_buddy(proc.pid))
proc.kill()
proc.wait()

home = Path(os.environ["DECK_GUY_HOME"])
guy.PIDFILE, guy.LOCKFILE = home / "t.pid", home / "t.lock"
guy.PIDFILE.write_text(str(os.getppid()))
ok("a stale pidfile naming somebody else does not stop him", guy.single_instance())
other = subprocess.run([sys.executable, "-c", "import fcntl,sys\n"
                        "f=open(sys.argv[1],'w')\n"
                        "try: fcntl.flock(f, fcntl.LOCK_EX|fcntl.LOCK_NB)\n"
                        "except BlockingIOError: sys.exit(7)", str(guy.LOCKFILE)])
check("a second one is locked out", other.returncode, 7)

guy.write_whole(home / "w.json", "{}")
check("files are replaced whole", ((home / "w.json").read_text(), (home / "w.json.tmp").exists()),
      ("{}", False))

print(f"\n{PASSED} passed, {len(FAILED)} failed")
for f in FAILED:
    print("  FAIL " + f)
sys.exit(1 if FAILED else 0)
