#!/usr/bin/env python3
"""Tests for the mod era: the socket, the avatar layout, mod sessions.

    python3 test_mod.py

No display. The bridge is exercised over a real Unix socket with the same HTTP
shapes the deck-buddy mod sends. Nothing on it may answer a permission prompt:
that is Claude Code's own dialog, in the terminal.
"""

import http.client
import json
import os
import socket
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).parent
TMP = tempfile.mkdtemp(prefix="deckguy-mod-")
os.environ["DECK_GUY_HOME"] = TMP

sys.path.insert(0, str(HERE))
import layout  # noqa: E402
from bridge import Bridge  # noqa: E402
from sessions import Session  # noqa: E402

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


class UnixHTTP(http.client.HTTPConnection):
    def __init__(self, path, timeout=5):
        super().__init__("buddy", timeout=timeout)
        self.unix_path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.unix_path)


def post(path, route, body, timeout=5):
    c = UnixHTTP(path, timeout)
    c.request("POST", route, json.dumps(body), {"content-type": "application/json"})
    r = c.getresponse()
    out = json.loads(r.read() or b"{}")
    c.close()
    return r.status, out


ASK = {"session_id": "s1", "id": "toolu_1", "tool": "Bash",
       "input": {"command": "pytest -q"}, "reason": "", "rule": "", "agent": ""}

# -------------------------------------------------------------- over the wire
print("bridge: over a real socket")

sock = os.path.join(TMP, "run", "buddy.sock")
cues = []
br = Bridge(sock, cue=lambda d: (cues.append(d), {"ok": True})[1]).start()
ok("bridge started", br is not None)
mode = stat.S_IMODE(os.stat(sock).st_mode)
check("socket is 0600", oct(mode), oct(0o600))
check("socket dir is 0700", oct(stat.S_IMODE(os.stat(os.path.dirname(sock)).st_mode)), oct(0o700))

check("/ping says he is running", post(sock, "/ping", {}), (200, {"ok": True}))
check("/cue reaches the daemon", (post(sock, "/cue", {"cue": "wave"})[0], cues), (200, [{"cue": "wave"}]))
# A session opened before the feature went still asks. 404 sends it to its dialog.
for gone in ("/ask", "/wait", "/answer", "/prefs"):
    status, out = post(sock, gone, ASK)
    check(f"{gone} is gone, and answers nothing", (status, "decision" in out), (404, False))

status, out = post(sock, "/nope", {})
check("unknown route is 404", status, 404)
c = UnixHTTP(sock)
c.request("POST", "/cue", "{not json", {"content-type": "application/json"})
check("bad json is 400", c.getresponse().status, 400)
c.close()
second = Bridge(sock).start()
check("a second daemon does not steal a live socket", second, None)

br.stop()
ok("socket removed on stop", not os.path.exists(sock))

# A stale socket file left by a crash is replaced, not refused.
open(sock, "w").close()
br2 = Bridge(sock).start()
ok("stale socket file replaced", br2 is not None)
if br2:
    br2.stop()

# --------------------------------------------------------------------- layout
print("layout: avatars and sidekicks")

row = layout.avatar_row(cx=800, body_w=120, ground_y=394, size=(60, 48), n=3, win_w=1920)
check("three avatars to his right", (len(row.rects), row.side, row.more), (3, 1, 0))
ok("first avatar clears his body", row.rects[0][0] >= 800 + 60, str(row.rects))
ok("feet on the ground", all(r[1] + r[3] == 394 for r in row.rects))
xs = [r[0] for r in row.rects]
ok("no overlap", all(b - a >= 60 for a, b in zip(xs, xs[1:])), str(xs))

row = layout.avatar_row(cx=1850, body_w=120, ground_y=394, size=(60, 48), n=3, win_w=1920)
check("no room on the right -> left", row.side, -1)
ok("left row stays on screen", min(r[0] for r in row.rects) >= layout.EDGE)
ok("left row clears his body", max(r[0] + r[2] for r in row.rects) <= 1850 - 60)

row = layout.avatar_row(cx=800, body_w=120, ground_y=394, size=(60, 48), n=9, win_w=1920)
check("cap and overflow", (len(row.rects), row.more), (layout.AVATAR_CAP, 3))
ok("+n label placed", row.more_at is not None)

row = layout.avatar_row(cx=200, body_w=120, ground_y=394, size=(60, 48), n=8, win_w=420)
ok("narrow strip never runs off screen",
   all(layout.EDGE <= r[0] and r[0] + r[2] <= 420 - layout.EDGE for r in row.rects), str(row.rects))
check("narrow strip counts what it dropped", len(row.rects) + row.more, 8)

av = layout.avatar_row(cx=800, body_w=120, ground_y=394, size=(60, 48), n=2, win_w=1920)
sk = layout.sidekick_row(cx=800, body_w=120, ground_y=394, size=(40, 32), n=2,
                         win_w=1920, avoid=av.side)
check("sidekicks take the other side", sk.side, -av.side)
check("zero of anything is an empty row", layout.avatar_row(800, 120, 394, (60, 48), 0, 1920).rects, [])
check("hit test", layout.hit([(10, 10, 5, 5), (20, 10, 5, 5)], 22, 12), 1)
check("hit test miss", layout.hit([(10, 10, 5, 5)], 0, 0), -1)

# ----------------------------------------------------------- mod sessions
print("sessions: what the mod writes")

MOD = {"source": "mod", "session_id": "abc", "state": "working", "event": "PreToolUse",
       "tool": "Bash", "cwd": "/home/x/api", "ts": 100, "prompt_ts": 90,
       "session_started": 50, "heartbeat": 100, "alert": "", "alert_msg": "",
       "input": {"command": "pytest -q"}, "phase": "tool",
       "metrics": {"model": "claude-opus-5-5", "effort": "high", "context": 42000,
                   "window": 200000, "cost": 1.25, "turns": 3},
       "pending": None, "agents": [{"id": "a1", "type": "Explore", "description": "scan"}]}

s = Session(MOD)
check("source", s.source, "mod")
check("tool phase shows the tool", s.label, "Bash pytest -q")
check("thinking phase", Session({**MOD, "phase": "thinking"}).label, "thinking")
check("responding phase", Session({**MOD, "phase": "responding"}).label, "writing")
check("hook sessions keep their label", Session({**MOD, "source": "", "phase": ""}).label,
      "Bash pytest -q")
m = s.metrics
ok("metrics come from the file", m is not None and m.live)
check("metric values", (m.context, m.window, m.cost, m.model, m.window_approx),
      (42000, 200000, 1.25, "claude-opus-5-5", False))
check("fill", round(m.fill, 2), 0.21)
check("subagents", [a["id"] for a in s.agents], ["a1"])
check("junk agents dropped", Session({**MOD, "agents": [1, "x", {"id": "ok"}]}).agents, [{"id": "ok"}])
check("one that has handed back is done", Session({**MOD, "agents": [
    {"id": "a", "tool": "SubagentHandback"}, {"id": "b", "tool": "Read x"}]}).agents, [{"id": "b", "tool": "Read x"}])
check("agents not a list", Session({**MOD, "agents": "nope"}).agents, [])
check("metrics junk", Session({**MOD, "metrics": "nope"}).metrics, None)

old = Session(MOD)
new = Session({**MOD, "metrics": {**MOD["metrics"], "cost": 2.0}})
new.inherit(old)
check("mod metrics are not overwritten by the old reading", new.metrics.cost, 2.0)

check("priority: permission alert", Session({**MOD, "alert": "permission_prompt"}).priority, 4)
check("priority: failed", Session({**MOD, "state": "error"}).priority, 3)
check("priority: running", s.priority, 2)
check("priority: done", Session({**MOD, "state": "jump"}).priority, 1)
check("priority: idle", Session({**MOD, "state": "idle"}).priority, 0)

# featured session is sticky; avatars keep a stable order
print("store: who he mirrors")
from sessions import SessionStore  # noqa: E402

def sess(sid, **kw):
    d = {**MOD, "session_id": sid, "pending": None, "alert": "", "agents": []}
    d.update(kw)
    return Session(d)

st = SessionStore(metrics=False)
a = sess("A", state="working", ts=100, session_started=10)
b = sess("B", state="working", ts=101, session_started=20)
st.sessions = {"A": a}
check("first featured", st.featured(now=102).id, "A")
st.sessions = {"A": a, "B": b}
check("busy peer does not steal him", st.featured(now=102).id, "A")
b2 = sess("B", state="working", ts=103, alert="permission_prompt", session_started=20)
st.sessions = {"A": a, "B": b2}
check("a session waiting on you does", st.featured(now=104).id, "B")
b3 = sess("B", state="idle", ts=104, session_started=20)
a2 = sess("A", state="working", ts=105, session_started=10)
st.sessions = {"A": a2, "B": b3}
check("quiet featured gives way to a busier one", st.featured(now=106).id, "A")
c = sess("C", state="working", ts=200, session_started=5)
st.sessions = {"A": a2, "B": b3, "C": c}
check("others oldest first, featured left out",
      [x.id for x in st.others(st.featured(now=201))], ["C", "B"])

# notify.sh steps aside for a session the mod owns, and still writes others.
print("notify.sh: steps aside for the mod")
sess_dir = Path(TMP) / "sessions"
sess_dir.mkdir(parents=True, exist_ok=True)
(Path(TMP) / "steps").mkdir(exist_ok=True)
owned = sess_dir / "owned.json"
owned.write_text(json.dumps(MOD) + "\n")
before = owned.read_text()
env = {**os.environ, "DECK_GUY_HOME": TMP, "DISPLAY": ""}
env.pop("WAYLAND_DISPLAY", None)
payload = json.dumps({"session_id": "owned", "hook_event_name": "PreToolUse",
                      "tool_name": "Read", "cwd": "/x"})
subprocess.run([str(HERE / "notify.sh"), "working"], input=payload, text=True, env=env,
               timeout=10)
check("mod-owned file untouched", owned.read_text(), before)
payload = json.dumps({"session_id": "plain", "hook_event_name": "PreToolUse",
                      "tool_name": "Read", "cwd": "/x"})
subprocess.run([str(HERE / "notify.sh"), "working"], input=payload, text=True, env=env,
               timeout=10)
plain = sess_dir / "plain.json"
ok("hook session still written", plain.exists() and '"tool":"Read"' in plain.read_text())

print()
print(f"{PASSED} passed, {len(FAILED)} failed")
for f in FAILED:
    print("  FAIL " + f)
sys.exit(1 if FAILED else 0)
