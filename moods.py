"""What Claude is doing, and what that looks like on him. One table.

This used to be spread over four files: the tool's outfit in sprites.py, the
priority and the label in sessions.py, the face in guy.py, the exceptions in all
of them. They disagreed at the edges. Now a session is matched against `TABLE`
from the top, the first row that fits wins, and everything that shows a session
(him, the small ones beside him, the badge, the bubble) reads the same row.

    mood_of(session)            -> Mood
    costume_for(tool, input)    -> "test", "git", ... or None
    reaction_to(last)           -> (expression, seconds, confetti) or None

No GTK, no clock of its own, nothing that can raise on a malformed session.
To teach him something new, add a row here and one in test_moods.py.
"""

import re
import time
from collections import namedtuple
from functools import lru_cache

TOOL = "<tool>"             # outfit: whatever the running tool wears

# posture   what the body does: idle, working, jump, error
# outfit    a costume name, TOOL, or None for bare
# face      an expression from face.py, or None to let the posture choose
# label     fixed words for the bubble, or None for "Tool target"
Mood = namedtuple("Mood", "name priority posture outfit face label why")

WAIT_AFTER = 4.0            # secs after a finished turn before the mug comes out
WAIT_MOST = 600.0           # a dev server runs for ever; he does not wait for ever
LIMIT_LOW = 90.0            # percent of a rate-limit window that counts as nearly out

_LIMIT_WORDS = re.compile(r"rate.?limit|usage limit|limit reached|overloaded|quota", re.I)


def is_limit(message):
    """Does this error read like a rate limit or an overloaded API?"""
    return bool(_LIMIT_WORDS.search(message or ""))


def _question(s, now):
    return s.alert == "elicitation_dialog"


def _permission(s, now):
    return s.alert == "permission_prompt"


def _failed(s, now):
    return s.state == "error" or s.alert == "session_failed"


def _limited(s, now):
    return _failed(s, now) and (s.failure in ("rate_limit", "overloaded")
                                or is_limit(s.alert_msg))


def _phase(name):
    return lambda s, now: s.state == "working" and s.phase == name


def _planning(s, now):
    return s.state == "working" and s.permission_mode == "plan" and costume_for(s.tool, s.input) in (None, "read")


def _waiting(s, now):
    return (s.background > 0 and s.state in ("jump", "idle")
            and WAIT_AFTER < now - s.ts < WAIT_MOST)


# Order is meaning: what only you can end, then what went wrong, then what is
# going on, then what is over.
TABLE = [
    (_question, Mood("question", 4, "working", TOOL, "asking", None,
                     "Claude asked you something. Head up, one brow raised, ? badge.")),
    (_permission, Mood("permission", 4, "working", TOOL, "worried", None,
                       "A permission prompt is waiting on you. ! badge.")),
    (_limited, Mood("limited", 3, "error", None, "tired", None,
                    "Stopped by a rate limit or an overloaded API. Out of breath, not broken.")),
    (_failed, Mood("failed", 3, "error", None, None, None,
                   "The session failed. Slumped and dizzy, red badge.")),
    (lambda s, now: s.alert == "tool_failed" and s.phase != "responding",
     Mood("tripped", 3, "working", TOOL, None, None,
          "One step failed. Winces, then carries on.")),
    (_phase("compacting"), Mood("compacting", 2, "working", "sweep", "content", "tidying up the context",
                                "Compacting the conversation. Sweeps up.")),
    (_phase("responding"), Mood("writing", 2, "working", None, "writing", "writing",
                                "Writing the reply. Types on a small laptop.")),
    (_planning, Mood("planning", 2, "working", "plan", None, None,
                     "Plan mode. Works on a blueprint.")),
    (_phase("thinking"), Mood("thinking", 2, "working", TOOL, "thinking", "thinking",
                              "Thinking. Looks up, Claude's spark over his head.")),
    (lambda s, now: s.state == "working",
     Mood("working", 2, "working", TOOL, None, None,
          "Running a tool, dressed for it.")),
    (_waiting, Mood("waiting", 1, "working", "wait", "content", "waiting on background work",
                    "The turn is over but something still runs in the background. Has a hot drink.")),
    (lambda s, now: s.state == "jump",
     Mood("done", 1, "jump", None, None, "done",
          "Finished. Jumps, higher for longer tasks.")),
    (lambda s, now: s.limit >= LIMIT_LOW,
     Mood("low", 0, "idle", None, "tired", None,
          "Idle, with over 90% of a rate-limit window used. Tired eyes.")),
    (lambda s, now: True, Mood("idle", 0, "idle", None, None, None,
                               "Nothing going on.")),
]


def mood_of(s, now=None):
    now = time.time() if now is None else now
    return next(mood for test, mood in TABLE if test(s, now))


def outfit_of(s, mood=None):
    """The costume a session has on right now, or None."""
    mood = mood or mood_of(s)
    return costume_for(s.tool, s.input) if mood.outfit is TOOL else mood.outfit


# ------------------------------------------------------------------ the tools
TOOL_COSTUME = {
    "Read": "read", "Grep": "read", "Glob": "read", "NotebookRead": "read", "LSP": "read",
    "ToolSearch": "scan", "WebFetch": "scan", "WebSearch": "scan",
    "Edit": "write", "Write": "write", "MultiEdit": "write", "NotebookEdit": "write",
    "Bash": "shell", "BashOutput": "wait", "KillShell": "shell",
    "Task": "cook", "Agent": "cook", "Workflow": "cook", "SendMessage": "cook",
    "Skill": "magic", "SlashCommand": "magic",
    "TodoWrite": "plan", "TaskCreate": "plan", "TaskUpdate": "plan", "TaskList": "plan",
    "TaskGet": "plan", "EnterPlanMode": "plan", "ExitPlanMode": "plan",
    "TaskOutput": "wait", "Monitor": "wait", "ScheduleWakeup": "wait",
}


def costume_for(tool, inp=None):
    if not isinstance(tool, str) or not tool:
        return None
    if tool == "Bash":
        command = inp.get("command") if isinstance(inp, dict) else None
        return _BASH_COSTUME[bash_kind(command if isinstance(command, str) else "")]
    if tool.startswith("mcp__"):
        return "plug"
    return TOOL_COSTUME.get(tool)


# ---------------------------------------------------------------- the commands
# Three calls in four are Bash, so one hard hat for all of them said nothing.
# Kinds, most telling first: in `cd api && git pull && pytest -q | tail` the
# tests are the point.
KINDS = [
    ("test", r"(py\.?test|jest|vitest|mocha|ava|tox|nox|rspec|phpunit|ctest|cypress|playwright|bats"
             r"|eslint|ruff|flake8|pylint|mypy|pyright|shellcheck|clippy|biome|golangci-lint)$"
             r"|(npm|pnpm|yarn|bun|deno|go|cargo|dotnet|make|just|gradlew?|mvnw?|mix|swift|zig|claude plugin)"
             r" (run |run-script )?(\S*[:_-])?(tests?|nextest|check|lint|vet|clippy|typecheck|type-check|validate|verify|t)([:_-]\S*)?$"
             r"|python -m (pytest|unittest|mypy|doctest|compileall|py_compile)$"
             r"|((python|node|bash|sh|ruby|php) |\./)(\S*/)?((\S*[_.-])?tests?([_.-]\S*)?(\.\w+)?|tests?/\S+)$"
             r"|tsc --noemit$|(bash|sh|node) (-n|--check)$"),
    ("git", r"(git|gh|glab|hub|jj|svn|hg)$"),
    ("pack", r"(npm|pnpm|yarn|bun|pip|uv|uv pip|poetry|cargo|gem|bundle|composer|brew|apt|apt-get|dnf|yum|pacman"
             r"|snap|flatpak|conda|mamba|go|pipx|deno|claude plugin|mix|pod|rustup|nvm)"
             r" (install|i|ci|add|get|update|upgrade|sync|require|remove|uninstall|download|deps\S*|-s)$"
             r"|python -m pip$|yarn$"),
    ("build", r"(make|cmake|ninja|meson|bazel|gcc|g\+\+|clang|rustc|javac|tsc|webpack|rollup|esbuild|vite|turbo|gradlew?|mvnw?"
              r"|ffmpeg|terraform|ansible\S*|packer)$"
              r"|(npm|pnpm|yarn|bun|cargo|go|docker|docker compose|podman|next|vite|dotnet|swift|zig|flutter|just)"
              r" (run |run-script )?(build|compile|bundle|release|publish|up|deploy|dist)([:_-]\S*)?$"),
    ("wait", r"(sleep|wait|watch)$"),
    ("scan", r"(curl|wget|http|https|xh|dig|nslookup|ping|host|whois)$"),
    ("shell", None),
    ("read", r"(cat|bat|less|more|head|tail|grep|egrep|fgrep|rg|ag|ack|find|fd|ls|tree|eza|exa|wc|sort|uniq|cut|awk|sed"
             r"|jq|yq|file|stat|diff|du|df|ps|which|type|realpath|readlink|basename|dirname|nl|xxd|strings|column|tr|pgrep|env|printenv|date|pwd|whoami|uname)$"),
]
_BASH_COSTUME = {"test": "test", "git": "git", "pack": "pack", "build": "build", "wait": "wait",
                 "scan": "scan", "shell": "shell", "read": "read"}
_KIND_RE = [(k, re.compile(r"(?:^|\s)?(?:" + r + ")", re.I) if r else None) for k, r in KINDS]
_RANK = {k: i for i, (k, _) in enumerate(KINDS)}

_NOISE = {"cd", "pushd", "popd", "echo", "printf", "export", "set", "unset", "true", "false", ":", "source", ".",
          "test", "[", "[[", "if", "then", "else", "fi", "do", "done", "for", "while", "exit", "return", "umask",
          "shopt", "trap", "local", "read", "tee", "case", "esac", "{", "}", "(", ")"}
_WRAPPER = {"sudo", "doas", "env", "time", "nice", "ionice", "nohup", "setsid", "stdbuf", "exec", "command", "xargs",
            "npx", "bunx", "pnpx", "uvx", "then", "do", "else", "!"}
_WRAPPER2 = {("uv", "run"), ("poetry", "run"), ("pipenv", "run"), ("pnpm", "exec"), ("npm", "exec"), ("yarn", "dlx"),
             ("pnpm", "dlx"), ("bundle", "exec"), ("rtk", "proxy")}
_HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1([^\n]*)\n(?:.*?\n)?\s*\2(?=\s|$)", re.S)
_QUOTED = re.compile(r"'[^']*'|\"(?:[^\"\\]|\\.)*\"")
_ASSIGN = re.compile(r"^\w+=\S*$")


def _segments(command):
    """The simple commands in a line, as word lists. Rough on purpose: this
    picks a hat, it does not decide what may run (that is rules.ts)."""
    text = _HEREDOC.sub(lambda m: m.group(3) + "\n", command)
    text = re.sub(r"<<-?\s*['\"]?\w+.*", "", text, flags=re.S)      # one cut short
    text = re.sub(r"\\\n", " ", text)
    # A quoted string is one word whatever is in it: `grep "a && pytest"`.
    text = _QUOTED.sub(lambda m: re.sub(r"[^\w./:@-]+", "_", m.group(0)[1:-1]) or "_", text)
    text = re.sub(r"\d?>&\d|&>>?|\d?>>?\s*\S+", " ", text)
    for part in re.split(r"&&|\|\||[;|\n&()]", text):
        words = part.split()
        while words:
            head = words[0].rsplit("/", 1)[-1] if not re.match(r"\./(?!gradlew|mvnw)", words[0]) else words[0]
            if _ASSIGN.match(words[0]) or head in _WRAPPER:
                words = words[1:]
                while words and (words[0].startswith("-") or _ASSIGN.match(words[0])):
                    words = words[1:]
            elif head == "timeout":
                words = words[1:]
                while words and (words[0].startswith("-") or re.match(r"^[\d.]+[smhd]?$", words[0])):
                    words = words[1:]
            elif tuple(words[:2]) in _WRAPPER2:
                words = words[2:]
            else:
                words = [re.sub(r"^python[\d.]*$", "python", re.sub(r"^pip[\d.]+$", "pip", head))] + words[1:]
                break
        if words:
            yield words


def _kind(words):
    # `git -C dir push`, `npm --prefix x run test`: flags are not the verb, but
    # `python -m`, `bash -n` and `tsc --noEmit` are nothing without theirs.
    keep = {"-m", "-n", "--check", "--noemit", "-s"}
    plain = [w for w in words if not w.startswith("-") or w.lower() in keep]
    tries = {" ".join(plain[:n]).lower() for n in (1, 2, 3)}
    for kind, pattern in _KIND_RE:
        if pattern and any(pattern.fullmatch(t) for t in tries):
            return kind
    return "shell"


@lru_cache(maxsize=256)
def bash_kind(command):
    """test, git, pack, build, wait, scan, read, or shell for anything else."""
    kinds = [_kind(w) for w in _segments(command[:4000]) if w[0] not in _NOISE]
    return min(kinds, key=_RANK.get) if kinds else "shell"


# --------------------------------------------------------------- the reactions
def reaction_to(last):
    """A feeling about a step that has just ended well: (face, secs, confetti).

    Only for the ones worth looking up for. A failure is an alert, and has its
    own face.
    """
    if not isinstance(last, dict) or last.get("ok") is not True or last.get("tool") != "Bash":
        return None
    inp = last.get("input")
    command = inp.get("command") if isinstance(inp, dict) else None
    if not isinstance(command, str):
        return None
    if bash_kind(command) == "test":
        return "proud", 2.6, 10
    if any(w[0] in ("git", "gh") and {"push", "commit", "merge", "create"} & set(w[1:4])
           for w in _segments(command[:4000])):
        return "proud", 1.8, 0
    return None


# How a turn ended, when it did not end with an answer.
ENDINGS = {"aborted": ("oops", 1.8), "refusal": ("wince", 1.8)}
