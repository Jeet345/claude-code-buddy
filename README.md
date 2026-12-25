# claude-buddy

A little clay creature who lives at the bottom of your screen and tells you what Claude Code
is doing. He dresses for the job — glasses and a book while Claude reads, a hard hat and a
wrench while it builds, lab goggles while it tests — shows Claude's thinking spark over his head, jumps when a task
finishes, puts headphones on while he waits for you, and falls asleep if you leave him
alone. A line above his head says which tool is running on what:

```
   ┌──────────────────────────┐
   │ Edit  src/auth.py    4s  │      the timer ticks, so a hung Bash call shows
   └─────────────▽────────────┘
           (buddy)                   hover him for project, session runtime and mode
```

The bubble appears while a step runs and fades a couple of seconds after it ends, so an
idle desktop has nothing on it but him.

He also **tells you when you are the blocker**: a permission prompt waiting in a terminal
you are not looking at puts an amber `!` on his shoulder and holds it there until you
answer. See [Attention](#attention) below.

Linux only, X11 or XWayland. No dependencies outside the distro packages below.

![what he does](preview.png)

`preview.png` is generated (`python3 build_vector.py --preview`) and is the reference for
what each pose, face and costume looks like — open it after any art change.

### What he wears

Every outfit is drawn as part of his body, so it squashes, leans and breathes with him, and
each one does something rather than just sitting there.

| Claude is… | He… |
|---|---|
| reading (`Read`, `Grep`, `Glob`) | wears round glasses, reads an open book, eyes running along the lines; turns a page now and then |
| editing (`Edit`, `Write`) | writes on a notepad, the handwriting appearing line by line |
| running tests, a linter, a type check | pushes lab goggles up and swirls a fizzing flask; proud, with confetti, when they pass |
| using `git` / `gh` | holds up a commit graph, a branch leaving and merging back |
| installing packages | wears a courier's cap while parcels drop into a box |
| building (`make`, `cargo build`, `npm run build`…) | wears a hard hat and strikes with a wrench, throwing sparks |
| running any other `Bash` | types at a small terminal and reads what comes back (`cat`, `grep`, `ls` count as reading) |
| using a skill | wears a wizard's hat and waves a wand |
| calling an MCP tool | plugs a cable in |
| in plan mode, or on its todo list | draws a blueprint |
| compacting the conversation | sweeps up |
| finished, with something still running in the background | has a hot drink and waits, for up to ten minutes |
| on the web (`WebFetch`, `WebSearch`) | sweeps a magnifying glass across the view, eyes following it |
| running subagents (`Task`, `Agent`) | wears a chef's hat and flips a pancake, watching it go up |
| thinking | shows Claude Code's own spinning spark over his head, after 1.5s |
| writing a reply | types on a laptop, its screen lighting his face |
| asking you a question | raises a brow, with a blue `?` badge — a permission prompt is a worried face and an amber `!` |
| tripped by a failed step | winces, and carries on |
| interrupted by you | looks caught out |
| stopped by a rate limit | is worn out rather than dizzy; tired eyes too when a limit is over 90% used |
| waiting on you for 20s | puts headphones on and nods along, notes floating up — off again the moment work starts |

---

## Requirements

| Need | Why | Debian / Ubuntu package |
|---|---|---|
| Python 3.8+ | everything | `python3` |
| PyGObject + GTK 3 | the window | `python3-gi`, `gir1.2-gtk-3.0` |
| **`python3-gi-cairo`** | the GI↔cairo bridge | `python3-gi-cairo` |
| *(optional)* Pillow | only for `build_sheet.py`, which bakes the retired pixel atlas | `python3-pil` |
| X11, or Wayland with XWayland | positioning and click-through | `xwayland` |
| *(optional)* libwnck | hiding for full-screen apps, but not for a full-screen terminal | `gir1.2-wnck-3.0` |

Any GTK 3.x and any PyGObject: the four APIs that moved between versions (the unix signal
handler, monitor geometry, monitor hotplug, and the context menu popup) are probed at
runtime rather than assumed, so 3.48 and 3.50+ both work. `install.sh` imports `guy.py`
during its check, so a version this code has not met fails at install time with a
traceback instead of silently never appearing.

**`python3-gi-cairo` is the one people miss.** `python3-cairo` alone is not enough — without
the bridge every frame raises `KeyError: 'could not find foreign type Region'` and nothing
draws. It is a separate package.

```bash
sudo apt install -y python3-gi python3-gi-cairo gir1.2-gtk-3.0
```

<details>
<summary>Other distros</summary>

```bash
# Fedora
sudo dnf install python3-gobject python3-cairo-gobject gtk3
# Arch
sudo pacman -S python-gobject python-cairo gtk3
# openSUSE
sudo zypper install python3-gobject-Gdk typelib-1_0-Gtk-3_0 python3-cairo
```
</details>

Not required: tkinter, ffmpeg, ImageMagick, any pip package, any network access.

### Wayland

He runs under **XWayland**, always. On GTK3's native Wayland backend `move()`,
`set_keep_above()` and `input_shape_combine_region()` are all silent no-ops — he lands
wherever the compositor likes, sits behind other windows, and swallows every click across
the strip. `notify.sh` sets `GDK_BACKEND=x11` for you; you only need XWayland present.

---

## Install

Copy the folder anywhere (`~/Desktop/claude-buddy` is the tested spot), then:

```bash
cd claude-buddy
./install.sh
```

Restart Claude Code afterwards (or run `/reload-plugins`).

### The mod, and why there are no hooks any more

Claude Code can load **mods**: a TypeScript module that hooks the engine's own events
from inside the process. `mod/deck-buddy/` is one, and `install.sh` installs it from this
folder (`claude plugin marketplace add .` then `claude plugin install deck-buddy@deck-guy`)
instead of writing ten hook entries into `settings.json`. It writes the same
`~/.deck-guy/sessions/<id>.json` the daemon already watched, so the daemon barely
noticed the swap — but it writes more than a hook ever could:

| | hooks + `notify.sh` | the mod |
|---|---|---|
| thinking vs writing a reply | guessed from the gap | `turn.step` says which |
| which call a permission prompt is about | spliced in from the last tool | `tool.check` hands over the exact call, at once |
| tokens, context, cost | tailed from the transcript JSONL | `session.measure`, the engine's own figures |
| subagents | not visible | `agent.spawn` / `SubagentStop` |
| cost per tool call | a bash fork, ~4ms ×2 | none |

`/buddy` in Claude Code shows what the mod sees: whether the daemon is reachable, the
guard switch, and the session's phase.

`./install.sh --hooks` wires the old hooks instead, for a Claude Code that cannot load
mods. Both can coexist: `notify.sh` steps aside for any session the mod owns.

### Permission prompts, and the guard

He only watches. When a prompt is waiting he looks worried, waves and wears an amber `!`;
you answer it in the terminal. There is no button for it on him.

`/buddy guard on` turns on a guard, off by default. It can only say no: it denies `rm -rf`,
force pushes, `git reset --hard`, `git clean -f`, writes to block devices, `chmod 777`, piping a
download into a shell, and edits to `.env` / SSH keys / credential files — even in
modes that would allow them — with a reason telling Claude to ask you.

### Many sessions

He mirrors the session that most wants you — **waiting on you > failed > running >
just finished > idle** — and every other live session stands beside him at half size.
Each one is labelled, so you know which is which without opening anything:

- **A name** at its feet: the project folder. When two sessions share one, also the branch
  (`web-app · feat/login`), or a few words of your first prompt (`web-app · fix login`), or
  `#1` and `#2` when neither tells them apart. `/buddy name payments` names a session
  yourself; `/buddy name` alone takes it back.
- **A colour**, on the name and as a scarf. It stays the same until the session ends, and a
  project gets its old colour back next time if nobody else has it.
- **The same name and dot in that session's own status line** (mod only), so the tab and the
  creature can be matched by eye.
- **A mark on the name:** `!` waiting on you, `×` failed, and the whole name filled in with a
  `✓` when it has **finished and you have not looked yet**. That one stays until you click it
  or write in that session again.

When something happens he says who and what, over the one it is about:
`api: needs permission`, `web-app: done, 4m`, `api #2: tests failed`. This works with the
speech bubble off too; the bubble setting is about reading out every step.

**Click him for the list of all of them:** what each is doing, for how long, context used and
cost, the ones that need you on top, and how much of each usage limit is gone. Click a line
for that session. With one session open the click shows its details.

He says so when a usage limit passes 80% and 95%. Sessions whose limits start over at
different times are on different accounts, and are listed apart. Claude Code does not tell a
mod which account that is, so there is no account name.

Hover any of them for its details, or click a small one to keep them up for a few seconds. Names and
colours live in `roster.py` and are kept in `~/.deck-guy/tags.json`.
The featured session's subagents trail behind him, smaller still, in his scarf colour and
labelled `agent: Explore` or `3 agents`, and leave when they finish. The other sessions'
are counted on their names, `web-app +2`. So: one creature with a
project name per session you have open. A `claude -p` run by a script has no window to go
back to and gets none.

**Background jobs** (mod only): a command, monitor or workflow Claude leaves running is counted
on the name, `web-app ⚙1`, and named in the list and the details. When Claude's turn ends he
says `web-app: done, 4m, 1 in background` and waits with a hot drink instead of jumping, for
ten minutes at most, since a dev server never ends. He says when a job ends: `web-app: npm run build finished, 4m`. Claude then takes a turn by itself;
that does not count as you having looked, so the `✓` stays.

That script is safe to re-run and does five things:

1. checks the dependencies — the exact cairo call that fails without the bridge, then an
   import of `guy.py` itself, which is the only thing that proves *this code* runs against
   *these* library versions (needs no display)
2. stops any running copy **by pid** and clears stale session state
3. bakes `sprites.png`, `sprites.json` and `preview.png` from `sprites.py`
4. installs the `deck-buddy` mod and removes his old hook entries from
   `~/.claude/settings.json` (backing it up first) — or, with `--hooks` or when the mod
   cannot load, merges the ten hook entries instead
5. starts the daemon and tells you the pid

The hook merge keeps every other key and every hook that is not his, and replaces
his own entries rather than appending to them — so re-running after moving the
folder fixes the paths instead of doubling them. It recognises its own entries by the
`notify.sh` at the end of the command, not by the folder name, because a folder gets
renamed and a rename that silently doubles every hook is not a good failure.

`./install.sh --check` runs step 1 only and changes nothing.

### Doing it by hand instead

If you would rather not run the script, this is all it does that matters:

```bash
python3 build_sheet.py && python3 build_sheet.py --preview
```

then add to `~/.claude/settings.json`, with **absolute paths** — hooks do not expand `~`
reliably in every context, and the arguments are not interchangeable:

```jsonc
{
  "hooks": {
    "SessionStart":       [{ "hooks": [{ "type": "command", "command": "/ABS/PATH/claude-buddy/notify.sh --ensure idle" }] }],
    "UserPromptSubmit":   [{ "hooks": [{ "type": "command", "command": "/ABS/PATH/claude-buddy/notify.sh --ensure prompt" }] }],
    "PreToolUse":         [{ "matcher": "*",
                             "hooks": [{ "type": "command", "command": "/ABS/PATH/claude-buddy/notify.sh working" }] }],
    "PostToolUse":        [{ "matcher": "*",
                             "hooks": [{ "type": "command", "command": "/ABS/PATH/claude-buddy/notify.sh working" }] }],
    "Stop":               [{ "hooks": [{ "type": "command", "command": "/ABS/PATH/claude-buddy/notify.sh jump" }] }],
    "SessionEnd":         [{ "hooks": [{ "type": "command", "command": "/ABS/PATH/claude-buddy/notify.sh idle" }] }],

    // attention - these four are what make him notice you are the blocker
    "Notification":       [{ "hooks": [{ "type": "command", "command": "/ABS/PATH/claude-buddy/notify.sh alert" }] }],
    "PostToolUseFailure": [{ "matcher": "*",
                             "hooks": [{ "type": "command", "command": "/ABS/PATH/claude-buddy/notify.sh alert" }] }],
    "PermissionDenied":   [{ "matcher": "*",
                             "hooks": [{ "type": "command", "command": "/ABS/PATH/claude-buddy/notify.sh working" }] }],
    "StopFailure":        [{ "hooks": [{ "type": "command", "command": "/ABS/PATH/claude-buddy/notify.sh error" }] }]
  }
}
```

`--ensure` is what launches the daemon. It is on `UserPromptSubmit` as well as
`SessionStart` so a daemon that died at 11am is back by your next prompt instead of staying
gone until you open a new session tomorrow — the check is `[ -r ]`, `read` and `kill -0`,
all bash builtins, so it costs about 0.1ms and never forks. The others only write state.
`PreToolUse` and `PostToolUse` fire on every single tool call, which is why `notify.sh` is a
bash script with no forks except one `mv` (~4ms per call, so ~8ms per tool call for the
pair).

`PostToolUse` and `PermissionDenied` look redundant — they say "working", which `PreToolUse`
already said. They are not: there is no *"the permission prompt was answered"* event, so the
badge clears on the next hook of any kind, and those two are the first thing that happens
after you approve or deny. Leave them out and the badge stays lit through the whole of the
tool run you just authorised.

**If you move the folder, rewrite those paths** — or just re-run `./install.sh` from the new
location.

---

## Running him

The daemon starts itself on your next Claude Code session. To drive it yourself:

```bash
env -u LD_LIBRARY_PATH -u GTK_PATH -u GIO_MODULE_DIR GDK_BACKEND=x11 python3 guy.py --demo
```

The `env -u` strip is needed if your shell has a snap-polluted environment, which breaks
GTK's linking. `notify.sh` always strips them.

| Flag | Does |
|---|---|
| `--demo` | cycles every pose and costume, ignores hooks — the fastest way to see the art |
| `--scale N` | pixel size, default 4 (he is 40×32 authored, so 160×128 on screen) |
| `--height N` | height of the invisible strip he lives in when Roam is Off, default 460 |
| `--idle-secs N` | seconds of nothing before he sleeps, default 300 |
| `--no-log` | print to the terminal instead of `guy.log` |
| `--no-shape` | skip click-through, for debugging where the window actually is |

Drag him with the mouse to move him. In Whole border mode, drag in any direction and
release to stick to the nearest edge; the edge and position persist in `pos.json`.
Off and Along the bottom keep horizontal dragging. Hover him for the readout panel.
**Click him** and he waves, shows the list of sessions, and takes down his own session's alert
and "finished" mark; click again to put the list away. A small one shows its own details.
**Right-click him for the menu**, which has:

| Item | Does |
|---|---|
| Your sessions | one line each with what it is doing, the ones that need you on top. Click one for its details |
| Show all sessions / Mark all as seen | the list, and every "finished" mark and alert taken down at once |
| **Notify me** → Desktop notifications | `notify-send` toasts for alerts. On by default, remembered |
| **Notify me** → Sound | a beep. **Off** by default, remembered. Independent of the toast |
| **Notify me** → Walk over if I miss a prompt | a prompt nobody answers for 2 minutes brings him to the middle of the screen to wave, and twice more 5 minutes apart. On by default, remembered |
| **Notify me** → Speech bubble for every step | reads out each step as it runs. Off, he only speaks when a session needs you, finishes or fails. Remembered in `prefs.json` |
| **Size** | Small / Medium / Large / Huge, applied live and remembered (`--scale` overrides) |
| **Roam** | Off (bottom strip only) / Along the bottom (wrap between screen edges) / Whole border (climb walls, turn smoothly around corners and walk upside down on the ceiling). Some idle walks become longer strolls; work and prompts bring him back to the floor. Remembered between runs |
| **Play** → Wave / Jump / Nap | play a state on demand |
| **Play** → Headphones on | skip the 20s wait and put them on now |
| **Play** → Go for a stroll | start a stroll now; in Whole border mode, walk one complete lap |
| **Play** → Peek / Slide / Drop | in Whole border mode, try the behaviour for his current edge; shown while idle |
| **Play** → Ball | drop a clay ball in. Drag it, flick it to throw it: it bounces off the screen edges and rolls to a stop. When he has nothing to do he watches it, jogs over and kicks it, and hops when a kick bounces well; throw it at him hard and it knocks him off his feet. Remembered |
| **Play** → Dress up | put on any outfit, for checking the art |
| Quit | stop the daemon, **and keep him stopped** |

**Throw him.** In Whole border mode, drag him and let go while still moving: he flies
with the speed you flicked him at, spinning. Whatever wall or ceiling he reaches first,
he sticks to, right where he hit it, with a squash and dust; thrown as hard as he can be,
he sticks there seeing stars for a moment. Thrown down at the floor instead, he bounces
about, settles upright, and if it was rough, sits dizzy with swirly eyes for a couple of
seconds. Stop before letting go and it is an ordinary drop. Grab him in mid-air to catch
him. Work that arrives while he is flying waits until he lands, and snaps him out of being
dizzy. The physics lives in `physics.py`.

While he explores the border, other sessions and subagents stay on the floor near his
home spot. Text stays upright and opens toward the inside of the screen, with the speech
bubble's tail pointing back at him. Saved edge positions adapt to changes in his size or
screen resolution. Work arriving during a drag is preserved and brings him to the floor
after release; the dragged edge is still remembered for the next restart.

In Whole border mode he occasionally peeks half out of a side edge, slides down a wall,
or lets go of the ceiling. Slides roll through the lower corner; drops end with a squash
and dust. These only happen while idle and stop when work or a prompt arrives. You can
also start the appropriate behaviour from the right-click menu. Choose Nap while he
is on the ceiling for a hanging nap, with a gentle sway and zzz drifting down.

The buddy hides while the active X11 application is full-screen, then returns when it
leaves full-screen. A full-screen terminal or editor does not count while a session is
running; recognising one needs libwnck. Native Wayland windows that the compositor does not
expose to XWayland cannot be detected.

**The toast and the sound are two switches because they are two situations**, and all four
combinations do something:

| Notifications | Sound | You get | Good for |
|---|---|---|---|
| on | off | badge + toast | the default: you are at the screen, looking at something else |
| on | on | badge + toast + beep | you wander off, or the terminal is on another workspace |
| **off** | **on** | **badge + beep** | nothing allowed to cover your work, but tell me out loud |
| off | off | badge only | you will look when you look |

The third row is the one worth knowing about — a sound reaches you when the screen is
covered or you are not at it, which is the case this whole feature exists for.

Claude Code's permission message is the same generic sentence whatever is blocked —
literally `Claude needs your permission`, with no tool in it — so the buddy splices in the
step that is actually stuck: **`Bash pytest -q - needs your permission`**. And several
sessions blocking at the same moment produce **one** toast that says how many, not one
popup each.

There is no "mute for an hour". The bottom row **is** mute, it says so on the label, and it
survives a restart — a timed one was a third route into a state these two already cover,
and the only thing it added was a way to be silenced without knowing it.

### Attention

The thing this is actually for: a session sitting on a permission prompt in a terminal you
are not looking at.

| What happened | What he does |
|---|---|
| Claude needs permission, or has been waiting on your input | amber `!` on his shoulder, he waves, the bubble says which session and keeps a running clock |
| A question dialog is open — Claude's own, or a mod's (commit-guard's approve / task ID) | the same, with the question as the message, until you answer |
| Still unanswered after 10s | a desktop toast, plus a beep if you turned sound on |
| Still unanswered after 5 min | one repeat of both, and then it stops |
| A tool failed | red `!`, no noise — a failed `grep` is a normal part of a session |
| The session itself failed, or stopped answering mid-tool | he slumps, red `!`, and a toast |

Both thresholds are in `prefs.json` as `alert_secs` and `alert_repeat_secs`. 10s reads as
aggressive and is not — see the 6-second caveat below, which puts the real figure nearer 16s
of a prompt sitting unanswered. Raise them if that turns out to be too keen.

**Answering it in the terminal clears everything within about 30ms.** That is the whole
design: the badge is cleared by the next hook event of any kind, so approving, denying, or
just carrying on all switch it off. Nothing here waits for a timeout.

Clicking him acknowledges that session's alert without answering it — the badge goes, the
alert stays gone until it clears on its own, and a *new* prompt gets a new badge. Another
session's prompt keeps its own alert until you have seen that one too.

Two honest limits:

- **Claude Code sits on the notification for about 6 seconds first.** It only notifies once
  you have not touched the keyboard for that long, which is good behaviour — but it means
  "he reacts instantly" is instant *from the notification*, not from the dialog opening.
  An idle-input notification waits 60s the same way.
- **`notify-send` is optional.** Without it you get the badge and nothing else, which is
  most of the value. Nothing is installed for you and nothing errors if it is missing.

**`python3 alerts.py` is the thing to run when you are not getting alerts.** It prints what
this machine can actually do and then sends one of each:

```
notify-send  /usr/bin/notify-send
sound        /usr/bin/canberra-gtk-play -i message
thresholds   first toast 10s unanswered, one repeat at 300s; the sound goes with both
```

Add `--quiet` to print without sending. If it says `NO USABLE PLAYER`, install
`libcanberra-gtk-module` (for `canberra-gtk-play`) or `pipewire-audio-client-libraries`
(for `pw-play`). **`aplay` alone is not enough** — it is ALSA's WAV player, and the
freedesktop sound theme is Ogg, which `aplay` will happily play as raw 8-bit noise at exit
code 0 rather than admit it cannot read it. It is only ever handed a WAV.

### The hover panel

```
project  claude-buddy
mode     acceptEdits
session  1h 04m
step     Bash pytest -q
elapsed  7s
waiting  Bash pytest -q - needs your permission  (41s)
context  44%  439k / 1.00M
         ████████░░░░░░░░░░░░░░
tokens   3.1M in · 249k out
cost     ~$16.00
model    claude-opus-5 high
```

The `waiting` row (or `failed`) only appears when there is something to say.
The bottom four rows come from your session's transcript file, which Claude Code writes as
it goes. **Context** is the one worth watching: it is the input tokens of the most recent
turn against the model's window, so it is what actually predicts a compaction — the bar
turns amber past 75% and red past 90%, and at those levels a small badge appears on his
shoulder so you can see it without hovering.

Two caveats, both deliberately visible in the UI rather than buried here:

- **Cost is an estimate and always shows a `~`.** It is tokens times a table in
  `prices.py`, with cache reads and cache writes priced separately. That table carries a
  `CHECKED` date; once it is more than 90 days old the figure is drawn grey.
- **The context window is not in the transcript**, so it also comes from a table. If your
  session ever reads higher than the table thinks possible, the window is re-estimated and
  every number in that row goes grey — meaning "this is a guess", not "this is fine".

A session attached partway through a very large transcript shows `(partial)` on the tokens
row: the running totals only count from where reading started, so they under-report.
`python3 dump_transcript.py` prints what is actually in your transcripts, which is the
first thing to run if these numbers ever look wrong.

**Quit means quit for the sitting.** Because `--ensure` runs on every prompt, Quit leaves a
marker at `~/.deck-guy/off` that the hooks respect, or it would undo itself within a minute.
Two things clear it: running `./notify.sh --ensure idle` by hand, and opening Claude Code
again. Both are you asking for him back; a mid-session hook never is. `/clear` and an
auto-compact fire `SessionStart` too, but they are the same sitting and leave him quit.

### Is it actually wired?

```bash
python3 check_hooks.py            # audit + exercise every event
python3 check_hooks.py --trace    # then use Claude Code, then re-run
```

Three separate questions, and the third is the one nothing else can answer:

1. **Is it wired?** settings.json against what `install.sh` writes — catches a moved folder,
   a half-finished install, a hand-edit, or the same hook wired twice.
2. **Is the event name still real?** Checked against the installed `claude` binary. A hook
   pointing at an event the CLI has renamed is silent, and silent looks exactly like
   working-with-nothing-to-say.
3. **Does it fire?** The session file only holds the *last* event, so one that fires and is
   overwritten a moment later leaves no evidence at all. `--trace` makes `notify.sh` append
   a line per call, which turns the question into arithmetic — including the `Pre/Post`
   pairing, where a shortfall means a badge that stays lit after you approve.

`--off` stops recording and deletes the log. When tracing is off the cost is one `[ -e ]`,
which is a shell builtin.

### Where the live state lives

```
~/.deck-guy/sessions/<session_id>.json   one file per running Claude Code session
~/.deck-guy/steps/<session_id>.*         turn timestamps
~/.deck-guy/off                          you chose Quit; hooks will not restart him
                                         until the next Claude Code launch
~/.deck-guy/events.log                   only while check_hooks.py --trace is on
```

`notify.sh` writes them on every hook event; the daemon watches the directory and deletes a
session when it ends or stops sending heartbeats. Deleting the whole `~/.deck-guy` directory
is safe at any time — it is rebuilt on the next event. Set `DECK_GUY_HOME` to move it.

### Stop / restart

```bash
kill "$(cat daemon.pid)"        # stop
./notify.sh --ensure idle       # start
```

**Do not `rm daemon.pid` to restart.** That bypasses the single-instance guard and you get
two creatures drawn on top of each other. Kill the pid in the file.

### Uninstall

```bash
./uninstall.sh              # stop him, unwire the hooks, clear ~/.deck-guy
./uninstall.sh --dry-run    # print what that would do and change nothing
./uninstall.sh --purge      # also his position, prefs, log and the baked art
```

It removes **only** his ten hook entries — recognised by the `notify.sh` at the end of the
command, same rule as the install — and leaves every other key and every other hook in
`settings.json` alone, with a backup at `settings.json.bak-deckguy-uninstall` taken only on
a run that actually removes something. Restart Claude Code afterwards so it stops loading
them.

A plain run keeps `pos.json` and `prefs.json`, so reinstalling puts him back where he was
with the same switches. It never deletes the folder — do that yourself:

```bash
rm -rf claude-buddy
```

---

## Troubleshooting

Start with `guy.log` in the project folder — he records every mode and costume change, which
is how both of the last two real bugs were found.

| Symptom | Cause |
|---|---|
| `KeyError: could not find foreign type Region` | `python3-gi-cairo` missing |
| `Couldn't find foreign struct converter for 'cairo.Context'` | same |
| `symbol lookup error: /snap/core20/.../libpthread.so.0` | snap environment; launch with the `env -u` prefix above |
| Nothing appears at all | read **`guy.crash.log`** first — it holds anything the daemon printed before it got as far as opening `guy.log`, which is where an import error lands. Empty file and still nothing: no `DISPLAY`/`WAYLAND_DISPLAY` (ssh), or run `guy.py --no-log` and read the traceback |
| `AttributeError: 'GLibUnix' object has no attribute 'signal_add'` | a build from before the PyGObject 3.48 fix — `git pull`, or see the version table in `PLAN.md` |
| He is behind other windows, or in the wrong place, or eats clicks | running on native Wayland instead of XWayland; check `GDK_BACKEND=x11` reached him |
| Two of him | `daemon.pid` was deleted while he was alive; `pkill -f 'guy\.py'` and start once |
| He never reacts to Claude | hooks not loaded (restart Claude Code), or the paths in `settings.json` point at the old folder |
| He reacts but never stops working | a session died without a `Stop`; he times out after 45s on his own |
| No bubble, but he still animates | the payload had no target field for that tool — expected for `BashOutput`, `WebSearch` and anything new; he shows the bare tool name |
| He is reacting to a session you closed | check `~/.deck-guy/sessions/` — a file with an old `heartbeat` should vanish within 45s; if it does not, the daemon is not running |
| No badge when a permission prompt is open | the `Notification` hook is not wired (re-run `./install.sh`, restart Claude Code), or you answered inside 6s — the CLI only notifies once you have been idle that long |
| Badge stays up after you answered | `PostToolUse` and `PermissionDenied` are missing from `settings.json`; without them nothing tells him you replied |
| Badge but never a toast or a sound | `grep alerts: guy.log` shows the thresholds he actually loaded; `grep toast guy.log` shows every one he sent. Answering or clicking him inside 10s is the alarm working |
| Toast but no sound | no player that reads Ogg — see the `alerts.py` note above; `aplay` on its own does not count |
| He slumps for no reason | a session went 45s without a heartbeat (mod) or a hook (hooks mode). Usually a terminal closed with Claude still running; click him to clear it |
| Sprites look wrong after editing `sprites.py` | re-run `python3 build_sheet.py`, then restart the daemon |
| `pgrep -f claude-buddy/guy.py` finds nothing | he was launched by relative path; match `guy\.py` or read `daemon.pid` |

---

## What is in here

```
guy.py           the daemon: the window, its frame loop, sessions and alerts
moods.py         what each state and command looks like, one table  <- start here to teach him something
creature.py      his state machine: modes, walks, jumps, falls, naps
pointer.py       clicks, drags, throws and the right-click menu
readout.py       bubble, hover panel and badges: what they say, where they go
crowd.py         the other sessions' avatars and the subagents' sidekicks
vector.py        draws him: body, clay lighting, weight, feet, thinking spark, laptop
face.py          eyes, brows, mouth and the expressions between them
costume.py       every outfit and what he does in it, headphones included  <- new outfits go here
vector_motion.py springs, blinks and oscillators everything moves on
vector_art.svg   his body's shapes; vector_props.svg the badges, zzz, puffs, shadows
build_vector.py  compiles the SVGs to vector_paths.py / vector_prop_paths.py; --preview
sprites.py       animation timing and the remaining small props
build_sheet.py   the old atlas baker, kept for the pixel-art history
mod/deck-buddy/  the Claude Code mod: session state, metrics, subagents, prompts
bridge.py        the socket the mod reaches him on: is he up, wave, and a session's name
layout.py        where the other sessions' avatars and the sidekicks stand
roam.py          rounded border positions and body rotation, independent of GTK
sessions.py      live sessions: parse, reap, work out what to call the target
bubble.py        the speech bubble, hover panel and context meter
transcript.py    tails the transcript JSONL for tokens, context and cost (hook sessions)
prices.py        the price table and context windows  <- this one rots, check it
alerts.py        who is waiting on you, escalation, toasts and sound
roster.py        which session is which: names, colours, news, "finished, not seen yet"
windows.py       is a full-screen window in the way, and is it a terminal
dump_transcript.py  what is really in a transcript today; run it when numbers look wrong
run_tests.py     every suite at once, off-screen, on a throwaway copy  <- run this one
test_moods.py    every row of the table, every kind of command
test_truth.py    no false alarms, no cheering at failures, no freezing
test_sessions.py python3 test_sessions.py    (no display needed)
test_transcript.py  python3 test_transcript.py  (no display needed)
test_alerts.py   python3 test_alerts.py      (no display needed)
test_windows.py  python3 test_windows.py     (no display needed)
test_roster.py   names, colours, news and marks, then the real window  (second half needs a display)
test_interactions.py  clicking him at the worst possible moment  (needs a display)
test_mod.py      bridge over a real socket, layout, mod sessions  (no display needed)
test_costume.py  every outfit drawn for seconds on end, what puts them on and off  (no display needed)
test_roam.py     wraps, border laps, corners, falls, edge projection and saved positions; GTK drag/readout checks with a display
check_hooks.py   are the hooks wired, real, and actually firing
notify.sh        the hook target (hooks mode); steps aside for mod sessions
install.sh       dependency check, art build, mod install (or hook wiring)
uninstall.sh     stop him, unwire the hooks, clear state  (--purge, --dry-run)
PLAN.md          how the pet is built and why, plus every gotcha hit
ROADMAP.md       the plan to turn him into a live Claude Code HUD
phases/          HUD and roaming plans, with current status in phases/README.md
```

To add a new activity: add its name to `NAMES` in `costume.py` with a `_move_<name>` (what
it does to his arms and gaze each frame) and a `_draw_<name>` (the outfit, in his 40×32
grid — his head's top edge is y=12, his right hand is `_hand(rig)`), add a `COSTUMES` timing
entry in `sprites.py`, a face in `face.py`, and say when he wears it in `moods.py` (a tool in
`TOOL_COSTUME`, a kind of command in `KINDS`, or a row in `TABLE`). No new branch in the state
machine. `python3 test_costume.py` draws it for seconds on end; `build_vector.py --preview`
shows it.
