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
      r.sync([sess("a", state="jump", ts=T + 410, prompt=T + 400, background=1, agents=[{"id": "x"}])], T + 412), [])
check("done when it is", r.sync([sess("a", state="jump", ts=T + 410, prompt=T + 400)], T + 450), [("a", "done, 10s")])
r.sync([sess("a", state="working", ts=T + 460, prompt=T + 400, phase="compacting")], T + 460)
check("compacting afterwards is not a new turn",
      (r.sync([sess("a", state="jump", ts=T + 470, prompt=T + 400)], T + 470), r.unseen("a")), ([], True))
r.sync([sess("a", state="working", ts=T + 480, prompt=T + 480)], T + 480)
check("a dev server left running does not hold it back",
      r.sync([sess("a", state="jump", ts=T + 484, prompt=T + 480, background=1)], T + 484), [("a", "done, 4s")])


# ------------------------------------------------------------- background jobs
def job(command, since, **kw):
    return dict(dict(id="j", tool="Bash", command=command, since=since), **kw)


r = R.Roster()
build = job("cd /x && npm run build | tee log", T + 2)
r.sync([sess("a", state="working", ts=T + 1, prompt=T + 1)], T + 1)
check("a job left running is mentioned", r.sync([sess("a", state="jump", ts=T + 9, prompt=T + 1, background=1,
                                                      jobs=[build])], T + 9), [("a", "done, 8s, 1 in background")])
over = [dict(build, status="completed", at=T + 242)]
check("it ends: its name and how long", r.sync([sess("a", state="jump", ts=T + 9, prompt=T + 1, ended_jobs=over)], T + 242),
      [("a", "npm run build finished, 4m")])
auto = dict(prompt=T + 1, ended_jobs=over, auto=True)
r.sync([sess("a", state="working", ts=T + 243, **auto)], T + 243)
ok("Claude answering it by itself is not you looking", r.unseen("a"))
check("nor a second finish", r.sync([sess("a", state="jump", ts=T + 245, **auto)], T + 245), [])
ok("the mark stays", r.unseen("a"))
r.seen("a")
r.sync([sess("a", state="working", ts=T + 700, **auto)], T + 700)
check("but after you have looked, more is news", r.sync([sess("a", state="jump", ts=T + 701, **auto)], T + 701),
      [("a", "done, 11m")])
r.sync([sess("a", state="working", ts=T + 710, prompt=T + 710)], T + 710)
ok("and your own prompt clears it", not r.unseen("a"))
bad = [dict(build, status="failed", at=T + 720), dict(build, status="killed", at=T + 721)]
check("a failed one says so, one you stopped does not", r.sync([sess("a", state="working", ts=T + 710, prompt=T + 710,
                                                                    ended_jobs=bad)], T + 721), [("a", "npm run build failed, 11m")])
for command, want in (("npm run dev", "npm run dev"), ("cd a; FOO=1 make -j4", "FOO=1 make -j4"), ("sleep 5", "sleep 5"),
                      ("export A=1\npython3 x.py > log 2>&1", "python3 x.py > log 2>&1"), ("", "background job")):
    check(f"job name {command!r}", S.job_name({"command": command}), want)
check("a monitor goes by its description", S.job_name({"description": "watch CI"}), "watch CI")
check("rubbish jobs", S.Session({"jobs": [1, "x", {"id": "k"}], "ended_jobs": "no"}).jobs, [{"id": "k"}])
r.sync([sess("a", ended_jobs=[{"at": "x"}, {"at": T + 800, "status": ["no"] and "odd"}])], T + 800)

r = R.Roster()
r.sync([sess("a")], T)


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

# ------------------------------------------------------- better than #1 and #2
r = R.Roster()
r.sync([sess("a", topic="fix login", branch="main")], T)
check("alone, the folder is enough", r.name("a"), "api")
two = [sess("a", topic="fix login", branch="main"), sess("b", started=T + 1, topic="write docs", branch="main")]
r.sync(two, T)
check("same branch: what each is about", [r.name("a"), r.name("b")], ["api · fix login", "api · write docs"])
r.sync([two[0], sess("b", started=T + 1, topic="write docs", branch="feat/docs")], T)
check("different branches: the branch", [r.name("a"), r.name("b")], ["api · main", "api · feat/docs"])
r.sync([two[0], sess("b", started=T + 1, branch="main")], T)
check("one that says nothing gets its number", [r.name("a"), r.name("b")], ["api · fix login", "api #2"])
r.sync([two[0], sess("b", started=T + 1, given="payments")], T)
check("your own name beats them all", r.name("b"), "payments")
r.sync(two[:1], T)
check("alone again, the name you know stays", r.name("a"), "api · main")

# ------------------------------------------------------------------- 3b. limits
def lim(kind, used, at):
    iso = time.strftime("%Y-%m-%dT%H:%M:%S.250Z", time.gmtime(at))
    return {"kind": kind, "used": used, "resets": iso}


r = R.Roster()
soon, late = T + 3600, T + 9000
check("79% is nobody's business", r.sync([sess("a", limits=[lim("five_hour", 79, soon)])], T), [])
said = r.sync([sess("a", limits=[lim("five_hour", 82, soon)])], T)
check("80% is", said, [("a", "5-hour limit 82% used, resets " + time.strftime("%H:%M", time.localtime(soon)))])
check("once, whichever session says it",
      r.sync([sess("a", limits=[lim("five_hour", 83, soon)]), sess("b", limits=[lim("five_hour", 84, soon + 5)])], T), [])
check("95% again", len(r.sync([sess("a", limits=[lim("five_hour", 96, soon)])], T)), 1)
both = [sess("a", limits=[lim("five_hour", 96, soon)]), sess("b", limits=[lim("five_hour", 85, late)])]
check("another account has its own", [n[0] for n in r.sync(both, T)], ["b"])
check("two windows, fullest first", [(o.used, o.sids) for o in R.limits(both, T)], [(96, ["a"]), (85, ["b"])])
check("one that started over is history", R.limits(both, T + 5000)[0].used, 85)
check("rubbish limits", S.Session({"limits": [1, {}, {"kind": "x", "resets": "soon"}, {"kind": 3}]}).limits, [])
check("limits that are not a list", S.Session({"limits": "no"}).limits, [])

# ------------------------------------------------------------------ 3c. silence
n = time.time()
ok("one that beats is missed in 20s", sess("a", heartbeat=n - 21, beat=5).stale(n) and not sess("a", heartbeat=n - 19, beat=5).stale(n))
ok("an older one keeps its 45", not sess("a", heartbeat=n - 40).stale(n) and sess("a", heartbeat=n - 46).stale(n))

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

    # clicking him with several open: all of them, the ones that need you on top
    d._pin = None
    for sid in "abc":
        old = json.loads((S.SESSIONS_DIR / f"{sid}.json").read_text())
        old.update(heartbeat=time.time(), agents=[], limits=[lim("five_hour", 40, time.time() + 3600)])
        old["metrics"] = {"context": 50000, "window": 200000, "cost": 1.5}
        (S.SESSIONS_DIR / f"{sid}.json").write_text(json.dumps(old))
    look()
    d.look_at(None)
    look()
    ok("the list is up", d.board.visible and d.readout_widget() is d.board)
    check("a line each", sorted(row[0] for row in d.board.rows), ["a", "b", "c"])
    check("waiting on top", [row[3] for row in d.board.rows][:2], ["wait", "wait"])
    check("figures on it", d.board.rows[0][4][2:], ("25%", "~$1.50"))
    ok("one account, one limit line", len(d.board.foot) == 1 and d.board.foot[0].startswith("5-hour limit 40%"), d.board.foot)
    bx, by, bw, bh = d._readout_geometry(d.board)
    ok("all of it on screen", bx >= 0 and by >= 0 and bx + bw <= d.win_w and by + bh <= d.win_h, (bx, by, bw, bh))
    last = d.board.rows[-1][0]
    y = next(y for y in range(bh) if d.board.row_at(y) == last) + 3
    d.on_motion(None, NS(x=bx + 40, y=by + y, x_root=0, y_root=0))
    look()
    check("the line under the pointer lights up", d.board.over, last)
    d._pin = (guy.ALL, 0)
    look()
    ok("and it stays up while you read", d.board.visible)
    click_at(bx + 40, by + y)
    look()
    ok("clicking a line shows that session", not d.board.visible and d.panel.visible
       and d._pin is not None and d._pin[0] in (last, None), d._pin)
    click_at(c.x, d.ground_y - 40)
    look()
    ok("and he brings the list back", d.board.visible)
    d._pin = None
    d.on_leave(None, None)

    # helpers of a small one are counted on its name
    small = next(s for s in "abc" if s != d.store.featured().id)
    old = json.loads((S.SESSIONS_DIR / f"{small}.json").read_text())
    (S.SESSIONS_DIR / f"{small}.json").write_text(json.dumps(dict(old, agents=[{"id": "1"}, {"id": "2"}])))
    look()
    ok("+2 on a small one", d._tags[small].name.endswith(" +2"), d._tags[small].name)

    # the right-click menu: sessions first, a few groups, Quit last
    shown = []
    guy.Gtk.Menu.popup_at_pointer = lambda self, _ev: shown.append(self)

    def items(menu):
        return {i.get_label() or "-": i for i in menu.get_children()}

    def menu():
        d.menu(NS(button=3, time=0))
        return shown[-1]

    d.roster._entries["a"].unseen = time.time()
    labels = [i.get_label() or "-" for i in menu().get_children()]
    ok("a line a session, the first waiting on you", "needs permission" in labels[0]
       and sum(": " in t for t in labels) == 3, labels)
    check("then the groups", labels[3:], ["Show all sessions", "Mark all as seen", "-", "Notify me", "Size", "Roam",
                                          "Play", "-", "Quit"])
    d._pin = None
    items(menu())["Show all sessions"].activate()
    look()
    ok("the list from the menu", d.board.visible)
    menu().get_children()[1].activate()
    look()
    ok("a session's line opens its details", d.panel.visible and not d.board.visible)
    menu().get_children()[1].activate()
    look()
    ok("and never closes them", d.panel.visible)
    before = (d.sp.scale, d.roam, d.alerts.toast, d.fetch)
    menu()
    check("opening it changes nothing", (d.sp.scale, d.roam, d.alerts.toast, d.fetch), before)
    note = items(items(menu())["Notify me"].get_submenu())
    note["Walk over if I miss a prompt"].set_active(False)
    ok("a switch switches, and is kept", not d.fetch and json.loads(guy.PREFS.read_text())["fetch"] is False)
    items(items(menu())["Notify me"].get_submenu())["Walk over if I miss a prompt"].set_active(True)
    play = items(items(menu())["Play"].get_submenu())
    dress = play["Dress up"].get_submenu()
    check("every outfit has a proper name", [k for k in guy.COSTUMES if k not in guy.pointer.OUTFITS], [])
    items(dress)["Git"].activate()
    check("and goes on", d.creature.costume, "git")
    for label in [k for k in play if k not in ("-", "Dress up", "Ball")]:
        play[label].activate()
        look()
    for size in ("Small", "Huge", "Small"):
        items(items(menu())["Size"].get_submenu())[size].set_active(True)
        look()
    check("size from the menu", d.sp.scale, 3)
    c = d.creature
    c.cancel_roam_action()
    c.set_mode("idle")
    alarms = {k: al.acked for k, al in d.alerts.live.items()}
    items(menu())["Mark all as seen"].activate()
    ok("all seen", not any(d.roster.unseen(x) for x in "abc") and d.alerts.current() is None)
    for k, was in alarms.items():
        if k in d.alerts.live:
            d.alerts.live[k].acked = was
    d._pin = None

    # background jobs: counted on the name, waited for, named in the list and the details
    keep = {f: f.read_text() for f in S.SESSIONS_DIR.glob("*.json")}
    for f in keep:
        f.unlink()
    now = time.time()
    jobs = [job("npm run build", now - 200)]
    c._enter("idle")                       # he had dozed off by now
    write("j", "shop", state="working", tool="Bash", prompt_ts=now - 210)
    look()
    write("j", "shop", state="jump", prompt_ts=now - 210, background=1, jobs=jobs)
    look(6)
    check("he waits with his mug, and does not jump", (c.mode, c.costume), ("working", "wait"))
    check("counted on the name", d._tags["j"].name, "shop ⚙1")
    check("in the list, by name and time", d.board_rows(time.time())[0][0][4][:2], ("background: npm run build", "3m"))
    d._pin = None
    d.look_at("j")
    look()
    ok("and in the details", any(row[:1] == ("background",) and "npm run build" in row[1] for row in d.panel.rows
                                 if isinstance(row, tuple)), d.panel.rows)
    d._pin = None
    write("j", "shop", state="jump", ts=now - 700, prompt_ts=now - 710, background=1, jobs=jobs * 6)
    look()
    ok("a server that never ends is not waited for", c.costume != "wait" or c.mode != "working", (c.mode, c.costume))
    check("but still counted", d._tags["j"].name, "shop ⚙6")
    ok("and listed", d.board_rows(time.time())[0][0][4][0].endswith("6 in background"), d.board_rows(time.time())[0])
    (S.SESSIONS_DIR / "j.json").unlink()
    for f, body in keep.items():
        f.write_text(body)
    look()

    # nobody answers: he comes to the middle, waves, and goes home on foot after
    c.x = c.home_x = 200.0
    c.border_s = c.border_y = None
    c.angle = 0.0
    a = next(al for al in d.alerts.live.values() if al.kind == "permission_prompt")
    for al in d.alerts.live.values():
        al.acked = al is not a
    now = time.time()
    d.update_fetch(now)
    check("not at once", a.fetched, 0)
    a.since = now - guy.FETCH_AFTER - 1
    c.set_mode("working")
    d.fetch = False
    d.update_fetch(now)
    check("not if you turned it off", a.fetched, 0)
    d.fetch = True
    seen, step = [], 0.0
    for i in range(20 * 30):
        now += 1 / 30
        c.update(1 / 30, now)
        d.update_fetch(now)
        seen.append(c.x)
        if c.anim == "wave":
            break
    ok("he walks to the middle and waves", abs(c.x - d.win_w / 2) < 2 and c.anim == "wave", (c.x, c.anim))
    ok("on foot", max(abs(p - q) for p, q in zip(seen, seen[1:])) < 8)
    check("once for now", a.fetched, 1)
    a.acked = True
    c.set_mode("idle")
    seen, roam, c.roam = [], c.roam, "off"      # a stroll of his own choosing would move home
    for i in range(40 * 30):
        now += 1 / 30
        if c.mode == "idle" and c.x != c.home_x and i % 30 == 0:
            c.start_patrol(now, 2)
        c.update(1 / 30, now)
        seen.append(c.x)
    c.roam = roam
    ok("then home, on foot too", abs(c.x - c.home_x) <= 160
       and max(abs(p - q) for p, q in zip(seen, seen[1:])) < 8, (c.x, max(abs(p - q) for p, q in zip(seen, seen[1:]))))

    # a killed terminal: gone in 20 seconds, and he says so
    write("dead", "web", state="working", beat=5, heartbeat=time.time() - 21)
    d._news.clear()
    d._telling = None
    write("dead2", "shop", state="idle", beat=5, heartbeat=time.time() - 21)
    look()
    ok("the dead are gone", "dead" not in d.store.sessions and "dead2" not in d.store.sessions)
    check("one that was busy is news, an idle one is not", [t for t in (d._telling, *d._news) if t and "stopped answering" in t[1]][0][1:2],
          ("web: stopped answering",))
    ok("just the one", sum("stopped" in t[1] for t in (d._telling or (0, ""), *d._news)) == 1)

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
