#!/usr/bin/env python3
"""Which session is which: a name and a colour each, what each one has to say,
and whether you have seen that it finished.

With several sessions open, "something finished" is only useful with a name on
it. Every live session gets:

    a name      its project folder; when two share one, also its branch, or what
                it is about, or #1 and #2. Or whatever you call it: /buddy name
    a colour    its own until it ends, and the same one next time if it is free
    a mark      "done" stays until you click him or write in that session again

The same name and dot go in that session's own status line (the mod asks for
them over the socket), so the tab and the creature can be matched by eye.

    r = Roster(path)
    for sid, text in r.sync(sessions, now): ...      # "done, 4m", "tests failed"
    r.name(sid), r.colour(sid), r.unseen(sid), r.seen(sid)

No GTK. Kept in ~/.deck-guy/tags.json, so restarting him changes nobody's colour.
"""

import json
import os
import time
from collections import namedtuple

import moods
from sessions import job_name

Colour = namedtuple("Colour", "word dot rgb")

# The dot is what a status line can show, so there is one colour per dot. Told
# apart from his terracotta first; the two closest to it come last.
COLOURS = [
    Colour("blue", "🔵", (0.18, 0.47, 0.86)),
    Colour("green", "🟢", (0.20, 0.60, 0.30)),
    Colour("purple", "🟣", (0.53, 0.31, 0.76)),
    Colour("yellow", "🟡", (0.93, 0.74, 0.14)),
    Colour("white", "⚪", (0.93, 0.93, 0.95)),
    Colour("black", "⚫", (0.20, 0.20, 0.24)),
    Colour("orange", "🟠", (0.95, 0.52, 0.10)),
    Colour("red", "🔴", (0.80, 0.14, 0.20)),
]

NAME_MAX = 20           # chars of a project name on a tag
FAILED_WORDS = {"test": "tests failed", "build": "build failed", "pack": "install failed"}
FRESH = 15.0            # secs: a failure or an ending older than this is not news
BACKGROUND_MOST = 600.0  # secs after a turn that an agent still at work holds back "done"
LIMIT_MARKS = (95, 80)  # percent of a limit at which he says so
LIMIT_NAMES = {"five_hour": "5-hour limit", "seven_day": "weekly limit", "spend_limit": "spend limit"}
REMEMBER = 60           # projects whose colour is kept for next time


def ago(secs):
    """`12s`, `4m`, `1h 03m`: how long it took, at a glance."""
    secs = max(0, int(secs))
    if secs < 60:
        return f"{secs}s"
    if secs < 3600:
        return f"{secs // 60}m"
    return f"{secs // 3600}h {secs % 3600 // 60:02d}m"


def alert_words(kind, message=""):
    """An alert in two or three words, or "" for one not worth interrupting for."""
    if kind == "permission_prompt":
        return "needs permission"
    if kind == "elicitation_dialog":
        return "has a question"
    if kind == "session_failed":
        return "hit a limit" if moods.is_limit(message) else "stopped on an error"
    if kind == "session_died":
        return message
    if kind == "tool_failed":
        return ""                      # an ordinary part of a turn; tests have their own words
    return message


def _cut(text, most):
    return text if len(text) <= most else text[:most - 1] + "…"


# ------------------------------------------------------------------- limits
class Limit:
    """One rate-limit window of one account, as its sessions report it."""

    def __init__(self, kind, used, resets, sid):
        self.kind, self.used, self.resets, self.sids = kind, used, resets, [sid]

    @property
    def title(self):
        return LIMIT_NAMES.get(self.kind, self.kind.replace("_", " "))

    def words(self, now):
        at = time.localtime(self.resets)
        when = time.strftime("%H:%M" if self.resets - now < 20 * 3600 else "%a %H:%M", at)
        return f"{self.title} {self.used:.0f}% used, resets {when}"


def _same(a, b):
    return abs(a - b) < 1800


def limits(sessions, now):
    """Every window there is a figure for, fullest first. Two sessions whose
    windows start over together are on one account; it can only have filled up
    since either spoke, so the higher figure is the later one."""
    out = []
    for s in sessions:
        for kind, used, resets in s.limits:
            if resets <= now:
                continue                       # started over since: the figure is history
            lim = next((o for o in out if o.kind == kind and _same(o.resets, resets)), None)
            if lim is None:
                out.append(Limit(kind, used, resets, s.id))
            else:
                lim.sids.append(s.id)
                if used > lim.used:
                    lim.used = used
    return sorted(out, key=lambda o: -o.used)


class Entry:
    KEPT = ("project", "number", "colour", "busy", "unseen", "prompt_ts", "failed_at", "job_at",
            "shared")
    __slots__ = KEPT + ("given", "topic", "branch")

    def __init__(self, project="", number=1, colour=0):
        self.project, self.number, self.colour = project, number, colour
        self.busy = False              # has worked since it was last announced
        self.unseen = 0.0              # when the turn you have not looked at ended
        self.prompt_ts = 0.0
        self.failed_at = 0.0
        self.job_at = 0.0
        self.shared = False            # has had a neighbour in its folder: keep the long name
        self.given = self.topic = self.branch = ""      # the session file says, every time

    def dump(self):
        return {k: getattr(self, k) for k in self.KEPT}

    @classmethod
    def load(cls, d):
        e = cls(str(d["project"]), int(d["number"]), int(d["colour"]) % len(COLOURS))
        e.busy = d.get("busy") is True
        e.shared = d.get("shared") is True
        for k in ("unseen", "prompt_ts", "failed_at", "job_at"):
            setattr(e, k, float(d.get(k) or 0.0))
        return e


class Roster:
    def __init__(self, path=None):
        self.path = path
        self._entries = {}
        self._last_colour = {}         # project -> the colour it had last
        self._warned = []              # [kind, starts over at, percent said]
        self._saved = None
        self._load()

    # --------------------------------------------------------------- reading
    def __contains__(self, sid):
        return sid in self._entries

    def name(self, sid):
        """`api`, or `api #2` when two sessions share the folder."""
        e = self._entries.get(sid)
        if e is None:
            return ""
        if e.given:
            return e.given
        name = e.project or "session"
        if not e.shared:
            return _cut(name, NAME_MAX)
        # a list first: the socket's thread asks too, while the main loop edits
        others = [o for o in list(self._entries.values()) if o is not e and o.project == e.project]
        for word in (e.branch, e.topic):
            if word and all(word not in (o.branch, o.topic) for o in others):
                return f"{_cut(name, 16)} · {_cut(word, 18)}"
        return f"{_cut(name, NAME_MAX)} #{e.number}"

    def colour(self, sid):
        e = self._entries.get(sid)
        return COLOURS[e.colour] if e else None

    def unseen(self, sid):
        e = self._entries.get(sid)
        return bool(e and e.unseen)

    def tag(self, sid):
        """For the session's own status line."""
        c = self.colour(sid)
        return {"ok": True, "name": self.name(sid), "dot": c.dot} if c else {"ok": False}

    # --------------------------------------------------------------- changing
    def seen(self, sid):
        e = self._entries.get(sid)
        if e is None or not e.unseen:
            return False
        e.unseen = 0.0
        self._save()
        return True

    def sync(self, sessions, now=None):
        """Match the live sessions, and return what is news: [(sid, words)]."""
        now = time.time() if now is None else now
        live = {s.id: s for s in sessions}
        for gone in set(self._entries) - set(live):
            del self._entries[gone]
        news = []
        for s in sorted(live.values(), key=lambda s: (s.started, s.id)):
            e = self._entries.get(s.id)
            if e is None:
                e = self._entries[s.id] = self._admit(s.project)
                e.busy = s.state == "jump" and now - s.ts < FRESH
                e.prompt_ts = s.prompt_ts
            elif s.project and s.project != e.project:
                e.project, e.number = s.project, self._number(s.project, but=e)
            e.given, e.topic, e.branch = s.given, s.topic, s.branch
            news += [(s.id, words) for words in self._news(e, s, now)]
        folders = [e.project for e in self._entries.values()]
        for e in self._entries.values():
            e.shared = e.shared or folders.count(e.project) > 1
        news += self._warn(sessions, now)
        self._save()
        return news

    def _news(self, e, s, now):
        out = []
        if s.prompt_ts != e.prompt_ts:         # you wrote in it: you are there
            e.prompt_ts = s.prompt_ts
            e.busy = True
            e.unseen = e.unseen if s.auto else 0.0
        if s.state == "working" and s.phase != "compacting":   # tidying up is not a turn
            e.busy = True
            e.unseen = e.unseen if s.auto else 0.0             # it woke by itself: you did not
        for job in s.ended_jobs:
            at = job.get("at")
            if not isinstance(at, (int, float)) or at <= e.job_at:
                continue
            e.job_at = at
            how = {"completed": "finished", "failed": "failed"}.get(job.get("status"))
            since = job.get("since")
            if how and now - at < FRESH and isinstance(since, (int, float)):
                out.append(f"{job_name(job)} {how}, {ago(at - since)}")
        at = (s.failed or {}).get("at")
        if isinstance(at, (int, float)) and at != e.failed_at:
            e.failed_at = at
            words = FAILED_WORDS.get(moods.costume_for(s.failed.get("tool"), s.failed.get("input")))
            if words and now - at < FRESH:
                out.append(words)
        if e.busy and s.state == "jump":
            # An agent still running means the answer so far, not the end of it.
            # A shell does not: a dev server never ends. It is only mentioned.
            if not (s.agents and now - s.ts < BACKGROUND_MOST):
                told = s.auto and e.unseen     # you have yet to see the last one
                e.busy, e.unseen = False, s.ts or now
                if not told:
                    left = f", {len(s.jobs)} in background" if s.jobs else ""
                    out.append(f"done, {ago(s.task_secs)}{left}")
        elif e.busy and s.state in ("idle", "error"):
            e.busy = False                     # you stopped it, or an alert says why
        return out

    def _warn(self, sessions, now):
        """A limit running out, once at each mark. All the sessions of an account
        share its limits, so whichever said so speaks for them."""
        self._warned = [w for w in self._warned if w[1] > now]
        out = []
        for lim in limits(sessions, now):
            mark = next((m for m in LIMIT_MARKS if lim.used >= m), None)
            if mark is None:
                continue
            said = next((w for w in self._warned if w[0] == lim.kind and _same(w[1], lim.resets)), None)
            if said is None:
                self._warned.append([lim.kind, lim.resets, mark])
            elif said[2] < mark:
                said[2] = mark
            else:
                continue
            out.append((lim.sids[0], lim.words(now)))
        return out

    # ------------------------------------------------------------- assigning
    def _admit(self, project):
        taken = [e.colour for e in self._entries.values()]
        colour = self._last_colour.get(project)
        if colour is None or colour in taken:
            # least used first, so eight sessions have eight colours
            colour = min(range(len(COLOURS)), key=lambda i: (taken.count(i), i))
        self._last_colour.pop(project, None)
        self._last_colour[project] = colour    # newest last
        while len(self._last_colour) > REMEMBER:
            self._last_colour.pop(next(iter(self._last_colour)))
        return Entry(project, self._number(project), colour)

    def _number(self, project, but=None):
        used = {e.number for e in self._entries.values() if e.project == project and e is not but}
        return next(n for n in range(1, len(used) + 2) if n not in used)

    # ------------------------------------------------------------------ disk
    def _load(self):
        if self.path is None:
            return
        try:
            with open(self.path) as fh:
                d = json.load(fh)
            self._entries = {str(k): Entry.load(v) for k, v in d["sessions"].items()}
            self._last_colour = {str(k): int(v) % len(COLOURS) for k, v in d["colours"].items()}
            self._warned = [[str(k), float(at), int(m)] for k, at, m in d.get("warned", [])]
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            self._entries, self._last_colour, self._warned = {}, {}, []    # missing or mangled: start over

    def _save(self):
        if self.path is None:
            return
        text = json.dumps({"sessions": {k: e.dump() for k, e in self._entries.items()},
                           "colours": self._last_colour, "warned": self._warned})
        if text == self._saved:
            return
        self._saved = text
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = f"{self.path}.tmp"
            with open(tmp, "w") as fh:
                fh.write(text)
            os.replace(tmp, self.path)
        except OSError:
            pass
