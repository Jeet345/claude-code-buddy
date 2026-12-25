#!/usr/bin/env python3
"""Every row of moods.TABLE, every kind of command, and what he makes of both.

    python3 test_moods.py

The first half is pure. The second drives a real Deck off session files, the way
the mod does, and is skipped without a display.
"""

import json
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ["DECK_GUY_HOME"] = tempfile.mkdtemp(prefix="deckguy-moods-")
os.environ.setdefault("GDK_BACKEND", "x11")
sys.path.insert(0, str(Path(__file__).parent))

import costume  # noqa: E402
import face  # noqa: E402
import moods  # noqa: E402
import sessions as S  # noqa: E402
import sprites  # noqa: E402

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


NOW = time.time()


def session(**kw):
    d = dict(source="mod", session_id="a", state="working", phase="tool", tool="Bash",
             input={"command": "npm test"}, cwd="/w/api", ts=NOW, prompt_ts=NOW,
             session_started=NOW, heartbeat=NOW)
    d.update(kw)
    return S.Session(d)


# ------------------------------------------------------- 1. a line for every row
#   mood          priority outfit  face        the session that shows it
ROWS = [
    ("question", 4, "test", "asking", dict(alert="elicitation_dialog")),
    ("permission", 4, "test", "worried", dict(alert="permission_prompt")),
    ("limited", 3, None, "tired", dict(state="error", failure="rate_limit", alert="session_failed")),
    ("limited", 3, None, "tired", dict(state="error", alert="session_failed", alert_msg="Usage limit reached")),
    ("failed", 3, None, None, dict(state="error", alert="session_failed", alert_msg="boom")),
    ("tripped", 3, "test", None, dict(alert="tool_failed", phase="thinking")),
    ("compacting", 2, "sweep", "content", dict(phase="compacting")),
    ("writing", 2, None, "writing", dict(phase="responding")),
    ("writing", 2, None, "writing", dict(phase="responding", alert="tool_failed")),  # over it
    ("planning", 2, "plan", None, dict(permission_mode="plan", tool="", phase="thinking")),
    ("planning", 2, "plan", None, dict(permission_mode="plan", tool="Read")),
    ("working", 2, "scan", None, dict(permission_mode="plan", tool="WebSearch")),
    ("thinking", 2, "test", "thinking", dict(phase="thinking")),
    ("working", 2, "test", None, {}),
    ("waiting", 1, "wait", "content", dict(state="jump", background=1, ts=NOW - 30)),
    ("waiting", 1, "wait", "content", dict(state="jump", background=1)),    # at once: it is not over
    ("done", 1, None, None, dict(state="jump", background=1, ts=NOW - 9999)),  # and not for ever
    ("done", 1, None, None, dict(state="jump", limit=99)),
    ("low", 0, None, "tired", dict(state="idle", limit=95)),
    ("idle", 0, None, None, dict(state="idle", limit=40)),
]
for name, priority, outfit, expression, kw in ROWS:
    s = session(**kw)
    m = moods.mood_of(s, NOW)
    check(f"{name} {kw}", (m.name, m.priority, moods.outfit_of(s, m), m.face),
          (name, priority, outfit, expression))
check("no row is untested", {m.name for _, m in moods.TABLE} - {r[0] for r in ROWS}, set())
check("rows are in order of urgency", [m.priority for _, m in moods.TABLE],
      sorted((m.priority for _, m in moods.TABLE), reverse=True))
for bad in ({}, {"input": 3, "tool": ["x"], "limit": "x", "background": None, "last": 7}):
    ok(f"a malformed session still has a mood {bad}", moods.mood_of(S.Session(bad)).name)

# Everything the table names has to exist, or he shows nothing and says nothing.
outfits = {m.outfit for _, m in moods.TABLE} | set(moods.TOOL_COSTUME.values()) | set(moods._BASH_COSTUME.values()) | {"plug"}
for o in outfits - {None, moods.TOOL}:
    ok(f"outfit {o} is drawn, timed and explained",
       o in costume.NAMES and o in costume.MOTION and o in sprites.COSTUMES
       and o in face.ANIM_EXPRESSION and o in dict(sprites.MEANING))
faces = {m.face for _, m in moods.TABLE} | {e for e, _ in moods.ENDINGS.values()} | {"proud"}
for f in faces - {None}:
    ok(f"face {f} exists", f in face.EXPRESSIONS)

# ----------------------------------------------------------- 2. what is it wearing
for tool, want in (("Skill", "magic"), ("mcp__linear__get_issue", "plug"), ("ToolSearch", "scan"),
                   ("Read", "read"), ("Edit", "write"), ("Agent", "cook"), ("TodoWrite", "plan"),
                   ("BrandNewTool", None), ("", None), (None, None)):
    check(f"{tool} wears", moods.costume_for(tool, {}), want)

BASH = {
    "test": ["pytest -q | tail", "cd api && git pull && python3 -m pytest -q", "npm test", "npm run test:unit",
             "npx tsc --noEmit", "make test", "FOO=1 timeout 60 go test ./...", "python3 run_tests.py",
             "python3 test_mod.py", "uv run pytest", "cargo clippy", "./gradlew test", "bash -n a.sh",
             "node_modules/.bin/eslint src", "claude plugin test mod", "python3 tests/smoke.py", "./test.sh"],
    "git": ["git -C /x push --force", "gh pr create -t x", "git log | head", "cd x; git status", "/usr/bin/git diff"],
    "pack": ["npm install", "npm ci", "sudo apt install foo", "yarn", "pip3 install x", "python3 -m pip install x",
             "uv pip install y", "cargo add serde"],
    "build": ["make", "npm run build", "npx tsc -p x", "go build ./...", "docker compose up -d", "cargo build --release"],
    "read": ["cat a.py; sed -n 1,3p b", "grep -rn 'a && pytest' .", "ls", "ps aux | grep pytest", "cat latest.txt",
             "echo hi > f && ls", "find . -name '*.py' | xargs grep x"],
    "scan": ["curl -s x | jq .", "wget x"],
    "wait": ["sleep 5"],
    "shell": ["python3 - <<'E'\nimport pytest\nE", "python3 - <<'E'\ngit push", "python3 x.py", "", "cd x",
              "node server.js", "python3 latest.py", "bash contest.sh", "'unbalanced", "rm -rf dist", "&& | ;"],
}
for kind, commands in BASH.items():
    for c in commands:
        check(f"`{c}` is", moods.bash_kind(c), kind)
a = time.perf_counter()
moods.bash_kind("a" * 4000 + " '" + "\\\"" * 2000)
moods.bash_kind("<<E " * 1000)
ok("a hostile command does not stall him", time.perf_counter() - a < 0.3, time.perf_counter() - a)

# ----------------------------------------------------------------- 3. feelings
step = lambda c, **kw: dict(dict(tool="Bash", input={"command": c}, ok=True, at=1), **kw)  # noqa: E731
check("passing tests: proud, with confetti", moods.reaction_to(step("pytest"))[::2], ("proud", 10))
check("a push: proud", moods.reaction_to(step("git add . && git push"))[0], "proud")
for quiet in (step("ls"), step("git status"), step("pytest", ok=False), step("x", tool="Read"), None, 4,
              {"ok": True, "tool": "Bash", "input": None}):
    check(f"nothing for {quiet}", moods.reaction_to(quiet), None)

# --------------------------------------------------- 4. the real thing, off disk
if not (os.environ.get("DISPLAY") or os.environ.get("BROADWAY_DISPLAY")):
    print("no display: skipping the window half")
else:
    import guy
    # his own files, not the ones of the buddy that lives in this folder
    guy.POS, guy.PREFS = S.ROOT / "pos.json", S.ROOT / "prefs.json"

    S.SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
    d = guy.Deck(guy.argparse.Namespace(demo=False, scale=3, height=400, idle_secs=300,
                                        no_shape=True, no_log=True))
    if d.bridge:
        d.bridge.stop()
    d.hide()
    d.alerts.toast = d.alerts.sound = False
    c = d.creature

    def show(**kw):
        t = time.time()
        doc = dict(source="mod", session_id="a", state="working", phase="tool", tool="Bash",
                   input={"command": "npm test"}, cwd="/w/api", ts=t, prompt_ts=t,
                   session_started=t, heartbeat=t, alert="", alert_msg="")
        doc.update(kw)
        (S.SESSIONS_DIR / "a.json").write_text(json.dumps(doc))
        d._react = ("", 0.0)
        d.store.reload(True)
        d.hear_heartbeat(t)
        d.on_alerts(t)
        d.update_face(t)
        return t

    show()
    check("tests", (c.mode, c.anim), ("working", "test"))
    show(input={"command": "git push"})
    check("then git, same tool", c.anim, "git")
    show(phase="responding")
    check("writing the reply takes the outfit off", (c.costume, c.expression), (None, "writing"))
    c.working_since -= 60
    c.update(0.01, time.time())
    ok("and a long reply is not a chef's hat", c.costume is None, c.costume)
    show(phase="compacting", tool="")
    check("compacting", c.anim, "sweep")
    show(tool="Skill", input={})
    check("a skill", c.anim, "magic")

    show(alert="elicitation_dialog", alert_msg="Which one?")
    c.anim = "test"                     # past the wave that calls you over
    d.update_face(time.time())
    check("a question", c.expression, "asking")
    show(alert="permission_prompt", alert_msg="needs you")
    c.anim = "test"
    d.update_face(time.time())
    check("is not a permission prompt", c.expression, "worried")

    show(phase="thinking", last=step("npm test", at=time.time()))
    check("passing tests make him proud", c.expression, "proud")
    ok("with confetti", any(p[6] == "confetti" for p in d.rig.particles))
    at = time.time()
    show(phase="thinking", last=step("npm test", at=at))
    show(phase="thinking", last=step("npm test", at=at), heartbeat=at + 1, ts=at + 1)
    check("once, not on every heartbeat", c.expression, "thinking")

    show(state="error", failure="rate_limit", alert="session_failed", alert_msg="rate limited")
    c._cue = None
    c._enter("error")
    d.update_face(time.time())
    check("a rate limit wears him out", c.expression, "tired")

    show(state="idle", ended="aborted")
    check("an interrupt catches him out", d._react[0], "oops")

    show(state="jump", background=2, ts=time.time() - 60)
    check("background work: waits with a mug", (c.mode, c.anim), ("working", "wait"))
    c.last_activity = time.time() - 20
    c.update(0.01, time.time() + 20)
    ok("and is not taken for dead", c.mode == "working", c.mode)
    show(state="jump", background=0, ts=time.time() - 60)
    check("done waiting", c.mode, "idle")

    check("a subagent dresses for its job", d._kid_anim("Bash npm test"), "test")
    check("or reads", (d._kid_anim(""), d._kid_anim(None), d._kid_anim("Odd")), ("read",) * 3)

print(f"\n{PASSED} passed, {len(FAILED)} failed")
for f in FAILED:
    print("  FAIL " + f)
sys.exit(1 if FAILED else 0)
