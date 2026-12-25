#!/usr/bin/env python3
"""Which session is which: names, colours, news, and "you have not seen this yet".

    python3 test_roster.py

The first half needs no display. The second drives the real window off session
files, because a right name over the wrong creature is still wrong.
"""

import json
import os
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace as NS

TMP = tempfile.mkdtemp(prefix="deckguy-roster-")
os.environ["DECK_GUY_HOME"] = TMP
os.environ.setdefault("GDK_BACKEND", "x11")
sys.path.insert(0, str(Path(__file__).parent))

import roster as R  # noqa: E402
import sessions as S  # noqa: E402

FAILED = []
PASSED = 0


def ok(label, cond, detail=""):
    global PASSED
    if cond:
        PASSED += 1
    else:
        FAILED.append(f"{label} {detail}".rstrip())


def check(label, got, want):
    ok(label, got == want, f"\n     got  {got!r}\n     want {want!r}")


T = 1000.0


def sess(sid, project="api", state="idle", ts=T, prompt=T, started=T, **kw):
    return S.Session(dict(dict(session_id=sid, cwd=f"/w/{project}", state=state, ts=ts, prompt_ts=prompt,
                               session_started=started, source="mod"), **kw))


# ------------------------------------------------------------------- 1. names
r = R.Roster()
r.sync([sess("a")], T)
check("one session is just its folder", r.name("a"), "api")
r.sync([sess("a"), sess("b", started=T + 1), sess("c", "web")], T)
check("two in a folder are numbered", [r.name(x) for x in "abc"], ["api #1", "api #2", "web"])
r.sync([sess("b", started=T + 1), sess("c", "web")], T)
check("the one left keeps the number you know it by", r.name("b"), "api #2")
r.sync([sess("b", started=T + 1), sess("d", started=T + 2)], T)
check("a new one takes the free number", [r.name("b"), r.name("d")], ["api #2", "api #1"])
check("nobody by that id", (r.name("zz"), r.colour("zz"), r.tag("zz")), ("", None, {"ok": False}))
r.sync([sess("l", "a-very-long-project-name-indeed")], T)
ok("long names are cut", len(r.name("l")) == R.NAME_MAX and r.name("l").endswith("…"), r.name("l"))
r.sync([S.Session({"session_id": "x"})], T)
check("no folder still has a name", r.name("x"), "session")

# ----------------------------------------------------------------- 2. colours
r = R.Roster()
many = [sess(str(i), f"p{i}", started=T + i) for i in range(9)]
r.sync(many[:8], T)
check("eight sessions, eight colours", len({r.colour(str(i)) for i in range(8)}), 8)
kept = r.colour("3")
r.sync(many, T)
ok("a ninth has to share", r.colour("8") in {r.colour(str(i)) for i in range(8)})
r.sync(many[3:], T)
check("others ending changes nobody's colour", r.colour("3"), kept)
r.sync([], T)
r.sync([sess("again", "p3")], T)
check("a project gets its colour back", r.colour("again"), kept)
check("the status line gets the same", r.tag("again"), {"ok": True, "name": "p3", "dot": kept.dot})

path = os.path.join(TMP, "t", "tags.json")
r = R.Roster(path)
r.sync([sess("a", "one"), sess("b", "two", state="working")], T)
r2 = R.Roster(path)
check("a restart keeps names and colours", [(r2.name(x), r2.colour(x)) for x in "ab"],
      [(r.name(x), r.colour(x)) for x in "ab"])
check("and hears of what finished meanwhile", r2.sync([sess("a", "one"), sess("b", "two", "jump", T + 90)], T + 200),
      [("b", "done, 1m")])
stamp = os.stat(path).st_mtime_ns
r2.sync([sess("a", "one"), sess("b", "two", "jump", T + 90)], T + 201)
check("nothing new, nothing written", os.stat(path).st_mtime_ns, stamp)
for junk in ("", "[]", '{"sessions": {"a": 1}, "colours": {}}', '{"sessions": {}}'):
    Path(path).write_text(junk)
    check(f"mangled file {junk[:14]!r} starts over", R.Roster(path)._entries, {})

# -------------------------------------------------------------------- 3. news
r = R.Roster()
check("an old finished turn is not news", r.sync([sess("a", state="jump", ts=T - 500)], T), [])
ok("nor unseen", not r.unseen("a"))
r.sync([sess("a", state="working", ts=T + 1, prompt=T + 1)], T + 1)
check("finishing is, once", [r.sync([sess("a", state="jump", ts=T + 253, prompt=T + 1)], T + 253 + i) for i in (0, 1)],
      [[("a", "done, 4m")], []])
ok("and stays unseen", r.unseen("a"))
ok("until looked at", r.seen("a") and not r.unseen("a") and not r.seen("a"))
r.sync([sess("a", state="working", ts=T + 300, prompt=T + 300)], T + 300)
r.sync([sess("a", state="jump", ts=T + 310, prompt=T + 300)], T + 310)
r.sync([sess("a", state="working", ts=T + 320, prompt=T + 320)], T + 320)
ok("writing in it again counts as looking", not r.unseen("a"))
check("a turn too short to be caught working is still caught",
      r.sync([sess("a", state="jump", ts=T + 331, prompt=T + 330)], T + 331), [("a", "done, 1s")])
r.sync([sess("a", state="working", ts=T + 340, prompt=T + 340)], T + 340)
check("one you stopped yourself is not", r.sync([sess("a", ts=T + 341, prompt=T + 340)], T + 341), [])
ok("nor unseen either", not r.unseen("a"))

r.sync([sess("a", state="working", ts=T + 400, prompt=T + 400)], T + 400)
check("an agent still running: not done yet",
      r.sync([sess("a", state="jump", ts=T + 410, prompt=T + 400, background=1)], T + 412), [])
check("done when it is", r.sync([sess("a", state="jump", ts=T + 410, prompt=T + 400)], T + 450), [("a", "done, 10s")])
r.sync([sess("a", state="working", ts=T + 460, prompt=T + 400, phase="compacting")], T + 460)
check("compacting afterwards is not a new turn",
      (r.sync([sess("a", state="jump", ts=T + 470, prompt=T + 400)], T + 470), r.unseen("a")), ([], True))


def broke(command, at, tool="Bash"):
    return dict(failed={"tool": tool, "input": {"command": command}, "at": at}, state="working")


check("failing tests are named", r.sync([sess("a", **broke("npm test", T + 500))], T + 500), [("a", "tests failed")])
check("once", r.sync([sess("a", **broke("npm test", T + 500))], T + 501), [])
check("a build", r.sync([sess("a", **broke("make", T + 510))], T + 510), [("a", "build failed")])
check("a failed grep is not news", r.sync([sess("a", **broke("grep x y", T + 520))], T + 520), [])
check("rubbish is not either", r.sync([sess("a", state="working", failed={"at": T + 530, "tool": 3, "input": []})],
                                      T + 530), [])

check("alerts in two words", [R.alert_words(k, m) for k, m in (
    ("permission_prompt", "x"), ("elicitation_dialog", "x"), ("session_failed", "boom"),
    ("session_failed", "Usage limit reached"), ("tool_failed", "grep"))],
    ["needs permission", "has a question", "stopped on an error", "hit a limit", ""])
check("how long", [R.ago(x) for x in (7, 252, 3780)], ["7s", "4m", "1h 03m"])

# --------------------------------------------------------------- 4. on screen
if not (os.environ.get("DISPLAY") or os.environ.get("BROADWAY_DISPLAY")):
    print("no display: skipping the window half")
else:
    import cairo
    import guy
    guy.POS, guy.PREFS = S.ROOT / "pos.json", S.ROOT / "prefs.json"
    guy.PREFS.write_text(json.dumps({"bubble": False, "scale": 3, "click_focus": True}))
    S.SESSIONS_DIR.mkdir(parents=True, exist_ok=True)

    def write(sid, project="api", **kw):
        now = time.time()
        doc = dict(source="mod", session_id=sid, state="idle", tool="", input={}, cwd=f"/w/{project}",
                   ts=now, prompt_ts=now, session_started=now, heartbeat=now, alert="", alert_msg="")
        doc.update(kw)
        (S.SESSIONS_DIR / f"{sid}.json").write_text(json.dumps(doc))

    d = guy.Deck(guy.argparse.Namespace(demo=False, scale=3, height=400, idle_secs=300, no_shape=True, no_log=True))
    d.hide()
    d.poll_fullscreen = lambda now: None
    d.alerts.toast = d.alerts.sound = False
    c = d.creature
    c.x = c.home_x = d.win_w / 2
    CR = cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, d.win_w, d.win_h + guy.TAG_SPACE))

    def look(frames=3):
        d.store.reload(True)
        for _ in range(frames):
            d._frame()
            d._paint(CR)

    t0 = time.time() - 60
    write("a", "api", state="working", tool="Bash", input={"command": "make"}, session_started=t0)
    look()
    check("he wears its colour", d.rig.scarf, d.roster.colour("a").rgb)
    check("one name, at his feet", [s for s, _r in d._tag_rects], ["a"])
    x, y, w, h = d._tag_rects[0][1]
    ok("under them, inside the window", d.ground_y <= y and y + h <= d.win_h + guy.TAG_SPACE, (y, h))
    ok("and centred on him", abs(x + w / 2 - c.x) <= 1)
    check("with the bubble off, steps are not read out", d.bubble.text, "")

    write("b", "a-longer-project", state="working", session_started=t0 + 1)
    write("c", "web", state="working", session_started=t0 + 2)
    look()
    check("a name for everybody", sorted(s for s, _r in d._tag_rects), ["a", "b", "c"])
    for sid in d._walk:
        d._walk[sid] = dict(d._avatar_rects).get(sid, (0,))[0]
    look()
    boxes = sorted(r for _s, r in d._tag_rects)
    ok("no two names overlap", all(p[0] + p[2] <= q[0] for p, q in zip(boxes, boxes[1:])), boxes)
    check("the small ones wear theirs", [d._avatars[s].scarf for s in "bc"], [d.roster.colour(s).rgb for s in "bc"])

    # a small one finishes
    write("b", "a-longer-project", state="jump", session_started=t0 + 1, prompt_ts=time.time() - 240)
    look()
    check("it says so, by name", d.bubble.text, "a-longer-project: done, 4m")
    check("in its colour", d.bubble.dot, d.roster.colour("b").rgb)
    bx, _by, bw, _bh = d._readout_geometry(d.bubble)
    ax, ay, aw, ah = dict(d._avatar_rects)["b"]
    ok("over its own head, not his", abs(bx + bw / 2 - (ax + aw / 2)) < 3, (bx, bw, ax, aw))
    check("its name is ticked", d._tags["b"].mark, "done")
    check("the others' are not", [d._tags[s].mark for s in "ac"], ["", ""])
    d._telling = ("b", "x", None, 0)
    look()
    d._bubble_until = 0
    look()
    check("the line goes away by itself", d.bubble.text, "")
    check("the tick does not", d._tags["b"].mark, "done")

    def click_at(x, y):
        at = NS(button=1, x=x, y=y, x_root=x, y_root=y)
        d.on_press(None, at)
        d.on_release(None, at)

    tx, ty, tw, th = dict(d._tag_rects)["b"]
    click_at(tx + tw / 2, ty + th / 2)
    look()
    check("clicking its name takes the tick down", d._tags["b"].mark, "")
    check("and shows its details", dict(row[:2] for row in d.panel.rows if isinstance(row, tuple))["session"],
          "a-longer-project")
    click_at(ax + aw / 2, ay + ah / 2)
    look()
    ok("clicking it again puts them away", not d.panel.visible)

    # one waits on you while another is being shown: only the right one is marked
    write("c", "web", state="working", alert="permission_prompt", alert_msg="Claude needs your permission",
          session_started=t0 + 2)
    look()
    check("he turns to the one that needs you", d.store.featured().id, "c")
    check("says who, in two words", d.bubble.text, "web: needs permission")
    check("in its colour too", (d.bubble.dot, d.rig.scarf), (d.roster.colour("c").rgb,) * 2)
    write("a", "api", state="working", alert="permission_prompt", alert_msg="Claude needs your permission",
          session_started=t0)
    look()
    check("two waiting, two marks", sorted(s for s in d._tags if d._tags[s].mark == "wait"), ["a", "c"])
    d.look_at("a")
    look()
    ok("seeing one leaves the other's alarm on", d.alerts.of("c") is not None and d.alerts.of("a") is None)
    check("its mark stays until you answer it", d._tags["a"].mark, "wait")

    # helpers: his colour and their own label, so none passes for a session
    solo = d.store.featured().id
    old = json.loads((S.SESSIONS_DIR / f"{solo}.json").read_text())
    kid = {"id": "k1", "type": "Explore", "tool": "Read x"}
    for kids, says in (([kid], "agent: Explore"), ([kid, {"id": "k2"}], "2 agents"),
                       ([dict(kid, tool="SubagentHandback")], "")):
        (S.SESSIONS_DIR / f"{solo}.json").write_text(json.dumps(dict(old, agents=kids, heartbeat=time.time())))
        look()
        d._walk.update({"k:" + k: r[0] for k, r in d._sidekick_rects})
        look()
        check(f"helpers are labelled {says!r}", (d._kids_tag.name, bool(d._kids_rect)), (says, bool(says)))
        if says:
            kx, ky, kw, _kh = d._kids_rect
            ok("clear of every name", all(kx + kw <= r[0] or kx >= r[0] + r[2] for _s, r in d._tag_rects),
               (d._kids_rect, d._tag_rects))
            check("in his colour", {r.scarf for r in d._sidekicks.values()}, {d.rig.scarf})
    check("a finished helper leaves", d._sidekick_rects, [])

    # up a wall and across the ceiling, the name stays on the screen and off the bubble
    for edge in ("left", "right", "ceiling", "floor"):
        c.border_s = c.border.distance(edge, 0.5)
        c.pose_on_border()
        d.update_tags()
        x, y, w, h = dict(d._tag_rects)[d.store.featured().id]
        ok(f"{edge}: his name is on screen", x >= 0 and y >= 0 and x + w <= d.win_w
           and y + h <= d.win_h + guy.TAG_SPACE, (x, y, w, h))
        d.bubble.set("web: needs permission")
        d._bubble_sid = "c"
        rx, ry, rw, rh = d._readout_geometry(d.bubble)
        ok(f"{edge}: and the bubble is not over it",
           rx >= x + w or rx + rw <= x or ry >= y + h or ry + rh <= y, ((x, y, w, h), (rx, ry, rw, rh)))
    c.border_s = c.border_y = None
    c.angle = 0

    for f in S.SESSIONS_DIR.glob("*.json"):
        f.unlink()
    look()
    check("nobody left, no names and no scarf", (d._tag_rects, d.rig.scarf), ([], None))
    click_at(c.x, d.ground_y - 40)
    look()
    ok("a click still answers", d.panel.visible)
    d._save_prefs()
    ok("the old switch is gone from his settings", "click_focus" not in json.loads(guy.PREFS.read_text()))
    check("the socket answers for them", (guy.Deck.look_at is not None, d.roster.tag("a")), (True, {"ok": False}))

print(f"\n{PASSED} passed, {len(FAILED)} failed")
for f in FAILED:
    print("  FAIL " + f)
sys.exit(1 if FAILED else 0)
