// claude-buddy's eyes inside Claude Code.
//
// Replaces settings.json hooks + notify.sh + transcript tailing. Every event
// arrives here typed, and the mod writes the same per-session file the daemon
// already watches (~/.deck-guy/sessions/<sid>.json), plus what hooks never
// had: the thinking/responding phase, live metrics, subagents, and the exact
// call a permission prompt is about.
//
// Claude Code may skip every `classic.*` hook of a mod a person installed (its
// built-in security default does, as of 2.1.358; the debug log says "bypassed").
// So nothing he shows depends on one: waiting, failures, subagents ending and
// the mode all come from typed events, and a classic hook only adds to that.
//
// He only watches. A permission prompt is answered in the terminal; he shows
// that one is waiting. `/buddy guard` is the one thing here that can stop a call.

import type { EngineInterface, Register } from 'claude-code'

import { endsOf, fields, guardHit, jobOf, short, target, topic } from './rules'
import type { Fields, Json } from './rules'

type $T = EngineInterface

const BEAT_MS = 5_000               // still here: a killed terminal shows as silence
const SYNC_BEATS = 3                // every so many beats, check on everything else too
const TAG_AFTER_MS = 1_500          // from a session's first write to asking his name for it
const ASK_MS = 2_000                // longest to wait for the daemon to answer

// An error result that is you saying no, or stopping it: not a failure.
const REFUSED = /user doesn't want to|user rejected|interrupted by user|permission to use .* (was|has been) denied/i

// What the session waits on, as the two kinds he has a face for.
const WAITS: Record<string, [string, string]> = {
  'permission prompt': ['permission_prompt', 'Claude needs your permission'],
  'sandbox request': ['permission_prompt', 'Claude needs your permission to leave the sandbox'],
  'worker request': ['permission_prompt', 'a subagent needs your permission'],
  'input needed': ['elicitation_dialog', 'Claude has a question for you'],
  'goal proposal': ['elicitation_dialog', 'Claude proposes a goal'],
}

// ------------------------------------------------------------------ the state
type Call = { tool: string; input: Fields }
type Job = { id: string; tool: string; command: string; description: string; since: number; most: number }
type Agent = { id: string; type: string; description: string; since: number; tool: string }

const S = {
  sid: '',
  cwd: '',
  transcript: '',
  mode: '',
  state: 'idle',
  event: '',
  tool: '',
  input: {} as Fields | Record<string, never>,
  phase: '',
  ts: 0,
  promptTs: 0,
  started: 0,
  alert: '',
  alertMsg: '',
  model: '',
  effort: '',
  context: 0,
  window: 0,
  cost: 0,
  turns: 0,
  running: new Map<string, Call>(),    // main-loop calls in flight, oldest first
  agents: new Map<string, Agent>(),
  jobs: new Map<string, Job>(),        // commands, monitors and workflows left running
  ended_jobs: [] as (Job & { status: string; at: number })[],   // the last few that ended
  auto: false,                         // this turn began by itself, not with something you wrote
  // The last step that ended well: he is proud of passing tests, and a failure
  // already has its own alert.
  last: null as { tool: string; input: Fields; ok: true; at: number } | null,
  // The last one that did not. Kept apart from the alert, which names no command.
  failed: null as { tool: string; input: Fields; at: number } | null,
  ended: '',                           // how the turn did: answer, aborted, refusal, error
  failure: '',                         // the engine's word for why it failed: rate_limit, ...
  tasks: 0,                            // background work as of the last classic Stop
  limit: 0,                            // the fullest rate-limit window, percent
  limits: [] as { kind: string; used: number; resets: string }[],
  given: '',                           // the name you gave it: /buddy name payments
  topic: '',                           // or what it is about, from your first prompt
  branch: '',
}

let root = ''           // ~/.deck-guy
let buddyDir = ''       // the folder holding guy.py, '' when not found
let guard = false
let reachable = false   // did the daemon answer the last time we asked?
let waking: '' | 'job' | 'timer' = ''   // what the coming turn was started by, when not by you
let waitingAlert = false // is the alert showing one that session.state raised?

const now = async ($: $T) => (await $.clock.now()) / 1000

// --------------------------------------------------------------- the writer
let writing: Promise<void> | null = null
let dirty = false

function write($: $T): Promise<void> {
  dirty = true
  if (!writing) {
    writing = (async () => {
      while (dirty) {
        dirty = false
        try {
          await writeOnce($)
        } catch {
          // a missing dir or a full disk costs one frame, never the session
        }
      }
      writing = null
    })()
  }
  return writing
}

async function writeOnce($: $T) {
  if (!S.sid || !root || !seen) return
  const t = await now($)
  const doc = {
    // `source` first: notify.sh reads only the first line to see the mod owns
    // this session and steps aside.
    source: 'mod',
    session_id: S.sid,
    state: S.state,
    event: S.event,
    tool: S.tool,
    cwd: S.cwd,
    transcript_path: S.transcript,
    permission_mode: S.mode,
    ts: S.ts || t,
    prompt_ts: S.promptTs || S.ts || t,
    session_started: S.started || t,
    heartbeat: t,
    beat: BEAT_MS / 1000,
    given: S.given,
    topic: S.topic,
    branch: S.branch,
    alert: S.alert,
    alert_msg: S.alertMsg,
    input: S.input,
    phase: S.phase,
    last: S.last,
    failed: S.failed,
    ended: S.ended,
    failure: S.failure,
    background: Math.max(S.tasks, S.agents.size + S.jobs.size),
    jobs: [...S.jobs.values()],
    ended_jobs: S.ended_jobs,
    auto: S.auto,
    limit: S.limit,
    limits: S.limits,
    metrics: {
      model: S.model, effort: S.effort, context: S.context,
      window: S.window, cost: S.cost, turns: S.turns,
    },
    agents: [...S.agents.values()],
  }
  // One line on purpose: `"source":"mod"` must be on the first line. Written
  // beside the real file and renamed over it, so the daemon never reads half.
  // Not named *.json, which is what the daemon and its reaper look for.
  const path = `${root}/sessions/${S.sid}.json`
  await $.fs.write(`${path}.tmp`, JSON.stringify(doc) + '\n')
  await $.fs.rename(`${path}.tmp`, path)
}

// ------------------------------------------------------------------ helpers
/** The tool's own arguments out of a tool.call envelope. */
function argsOf(e: unknown): Json {
  const { tool: _t, tool_use_id: _i, consent: _c, agentId: _a, requestMeta: _r, ...rest } = e as Json
  return rest
}

let calls = 0

/** Point tool / input / phase at the newest call still running. */
function showRunning() {
  const last = [...S.running.values()].pop()
  if (last) {
    S.tool = last.tool
    S.input = last.input
    S.phase = 'tool'
  } else if (S.state === 'working') {
    S.phase = 'thinking'
  }
}

async function stamp($: $T, event: string) {
  S.event = event
  S.ts = await now($)
}

function clearAlert() {
  S.alert = ''
  S.alertMsg = ''
}

function setAlert(kind: string, msg: string) {
  S.alert = kind
  S.alertMsg = short(msg)
}

// ------------------------------------------------------------ daemon socket
async function call($: $T, path: string, body: Json, ms: number): Promise<Json | null> {
  if (!root) return null
  let timer: { cancel: () => void } | undefined
  const late = new Promise<null>(r => { timer = $.clock.after(ms, () => r(null)) })
  const reply = $.http
    .fetch(`http://buddy${path}`, {
      method: 'POST',
      socketPath: `${root}/buddy.sock`,
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify(body),
    })
    .then(r => (r.ok ? (JSON.parse(r.text) as Json) : null))
    .catch(() => null)
  try {
    return await Promise.race([reply, late])
  } finally {
    timer?.cancel()
  }
}

// --------------------------------------------------------------- the daemon
async function findBuddy($: $T): Promise<string> {
  const home = (await $.env.get('HOME')) ?? ''
  const pinned = await $.env.get('CLAUDE_BUDDY_DIR')
  // The mod ships inside the repo at mod/deck-buddy, so guy.py is two up -
  // from its real path, since a dev folder may reach it through a link.
  const real = await $.fs.stat($.plugin.root, { resolve: true })
    .then(s => s.realPath ?? $.plugin.root).catch(() => $.plugin.root)
  const candidates = [
    pinned ?? '',
    `${real}/../..`,
    `${home}/Desktop/claude-code-buddy`,
    `${home}/Desktop/claude-buddy`,
  ]
  for (const dir of candidates) {
    if (dir && (await $.fs.exists(`${dir}/guy.py`).catch(() => false))) return dir
  }
  return ''
}

/** Does he answer? Failing that (he may still be starting), is the pid he left
 * really him: after a crash or a reboot that number can be anybody's. */
async function alive($: $T): Promise<boolean> {
  if (await call($, '/ping', {}, ASK_MS)) return true
  try {
    const pid = (await $.fs.read(`${buddyDir}/daemon.pid`)).trim()
    if (!/^\d+$/.test(pid)) return false
    return /(^|[\0/])guy\.py(\0|$)/.test(await $.fs.read(`/proc/${pid}/cmdline`))
  } catch {
    return false
  }
}

/** Same rules notify.sh had: start him unless he was quit this sitting. */
async function ensureDaemon($: $T, source: string) {
  if (!buddyDir) return
  const display = (await $.env.get('DISPLAY')) || (await $.env.get('WAYLAND_DISPLAY'))
  if (!display) return
  const offMarker = `${root}/off`
  if (source === 'startup' || source === 'resume') {
    await $.process.run(['rm', '-f', offMarker], { timeoutMs: 2_000 }).catch(() => null)
  } else if (await $.fs.exists(offMarker).catch(() => false)) {
    return
  }
  if (await alive($)) return
  // The env strip and GDK_BACKEND=x11 are why notify.sh launched him this way:
  // snap breaks GTK's linking, and GTK3 on native Wayland cannot place him.
  await $.process.run([
    'sh', '-c',
    'exec setsid --fork env -u LD_LIBRARY_PATH -u GTK_PATH -u GIO_MODULE_DIR ' +
      'GDK_BACKEND=x11 python3 "$1/guy.py" >"$1/guy.crash.log" 2>&1 </dev/null',
    'sh', buddyDir,
  ], { timeoutMs: 5_000 }).catch(() => null)
}

/** This session's name and colour, as the buddy wears them, in the status line:
 * the same dot on the creature and in the tab says which belongs to which. */
let shownTag: string | undefined
async function showTag($: $T) {
  const r = await call($, '/tag', { session_id: S.sid }, ASK_MS)
  const text = r && typeof r.name === 'string' && r.name ? `${String(r.dot ?? '')} ${r.name}`.trim() : undefined
  if (text === shownTag) return
  shownTag = text
  $.ui.status(text)
}

/** Which agents are at work, by the engine's own list. Their ends arrive as
 * events too, but one missed end would leave a helper standing there for good. */
const AT_WORK = new Set(['pending', 'running', 'waiting'])
async function syncAgents($: $T) {
  const list = await $.agent.list().catch(() => null)
  if (!list) return
  const working = new Map(list.filter(a => AT_WORK.has(a.status)).map(a => [a.id, a]))
  for (const id of [...S.agents.keys()]) if (!working.has(id)) S.agents.delete(id)
  for (const [id, a] of working) {
    if (!S.agents.has(id)) {
      S.agents.set(id, { id, type: a.type, description: a.description.slice(0, 80), since: await now($), tool: '' })
    }
  }
}

/** /clear, /resume and the like change the session under us, with no event that
 * says so. The old file has to end, or it stands there as somebody extra. */
async function syncSession($: $T) {
  const sid = await $.session.id().catch(() => S.sid)
  if (!sid || sid === S.sid) return
  await changeSession($, sid, await $.session.cwd().catch(() => ''))
}

/** End the old session's file and start the new one with nothing of the old:
 * not its name, its topic, its last step or how its last turn ended. */
async function changeSession($: $T, sid: string, cwd: string) {
  if (S.sid) {
    S.state = 'ended'
    await write($)
  }
  S.sid = sid
  S.cwd = cwd || S.cwd
  S.started = S.ts = await now($)
  S.promptTs = 0
  S.state = 'idle'
  S.tool = S.phase = S.ended = S.failure = ''
  S.input = {}
  S.agents.clear()
  S.running.clear()
  S.jobs.clear()
  S.ended_jobs = []
  S.turns = S.cost = S.tasks = 0
  S.last = S.failed = null
  S.topic = ''
  clearAlert()
  await syncLabels($)
}

/** What tells this session from another in the same folder: the name you gave
 * it, the branch, and what it is about. */
async function syncLabels($: $T) {
  const names = (await $.store.get('names').catch(() => null)) as Record<string, string> | null
  S.given = names?.[S.sid] ?? ''
  if (!S.topic) {
    const all = await $.session.messages().catch(() => [])
    for (const m of all.slice(0, 40)) if (m.role === 'user' && (S.topic = topic(m.text))) break
  }
  await syncBranch($)
}

async function syncBranch($: $T) {
  S.branch = short((await $.vcs.detect({ path: S.cwd }).catch(() => null))?.branch, 60)
}

const NAMES_KEPT = 50
async function giveName($: $T, name: string) {
  const names = { ...((await $.store.get('names').catch(() => null)) as Record<string, string> | null) }
  delete names[S.sid]
  if (name) names[S.sid] = name
  await $.store.set('names', Object.fromEntries(Object.entries(names).slice(-NAMES_KEPT)))
  S.given = name
  await write($)
  $.clock.after(TAG_AFTER_MS, () => { void showTag($) })
}

const ENDS_KEPT = 5
async function endJob($: $T, id: string, status: string) {
  const job = S.jobs.get(id)
  if (!job) return
  S.jobs.delete(id)
  S.ended_jobs = [...S.ended_jobs, { ...job, status, at: await now($) }].slice(-ENDS_KEPT)
}

/** A monitor is over at its deadline, whether or not anything says so. */
async function syncJobs($: $T) {
  const t = await now($)
  for (const j of [...S.jobs.values()]) if (j.most > 0 && t > j.since + j.most + 30) S.jobs.delete(j.id)
}

/** Is there a window to go and look at? A `claude -p` some script or tool runs
 * in the background is nobody's session to track, and gets no creature. */
let seen = true
async function syncSeen($: $T, interactive: boolean) {
  seen = interactive || (await $.session.surfaces().catch(() => [])).length > 0
}

async function refreshReachable($: $T) {
  reachable = (await call($, '/ping', {}, ASK_MS)) !== null
}

function statusText(): string {
  const lines = [
    `buddy:    ${buddyDir || 'guy.py not found (set CLAUDE_BUDDY_DIR)'}`,
    `tag:      ${shownTag ?? '-'}`,
    `session:  ${S.sid || '?'}  ${S.state}${S.phase ? ` (${S.phase})` : ''}`,
    `daemon:   ${reachable ? 'running' : 'not reachable'}`,
    `guard:    ${guard ? 'on' : 'off'}`,
    `subagents: ${S.agents.size}`,
    `background: ${S.jobs.size}`,
  ]
  return lines.join('\n')
}

// ------------------------------------------------------------------ register
export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    const home = (await $.env.get('HOME')) ?? ''
    root = (await $.env.get('DECK_GUY_HOME')) || `${home}/.deck-guy`
    S.cwd = e.cwd
    S.sid = S.sid || (await $.session.id().catch(() => ''))
    S.started = S.started || (await now($))
    S.ts = S.ts || S.started
    buddyDir = await findBuddy($)
    guard = (await $.store.get('guard').catch(() => false)) === true
    const mode = await $.state.get({ plugin: 'engine', key: 'mode' }).catch(() => undefined)
    if (typeof mode?.value === 'string') S.mode = mode.value

    await $.command.register({
      name: 'buddy',
      description: 'claude-buddy: status, name this session, guard on|off, start, wave',
      argumentHint: '[name <what to call it> | guard on|off | start | wave]',
    })

    seen = e.isInteractive || e.surface !== null
    let beats = 0
    $.clock.every(BEAT_MS, async () => {
      if (++beats % SYNC_BEATS) return write($)
      if (!seen) await syncSeen($, e.isInteractive)      // an app may open it later
      await syncSession($)
      await syncAgents($)
      await syncJobs($)
      await write($)
      if (e.isInteractive) await showTag($)    // he may have been restarted, or a twin opened
    })
    await syncLabels($)
    await syncAgents($)                        // a reload mid-task: they are still out there
    if (e.isInteractive) await ensureDaemon($, 'startup')
    await write($)
    // He hears of a new session from its file, so give him a moment to read it.
    if (e.isInteractive) $.clock.after(TAG_AFTER_MS, () => { void showTag($) })
    return next(e)
  })

  // Carries what session.start does not: the id after a /clear, the source,
  // the transcript path (still handy for the hook-era fallback).
  on('classic.SessionStart', async ($, e, next) => {
    if (e.source === 'compact' && S.sid === e.session_id) {
      // The same sitting, mid-task: not a new session, and not idle.
      S.transcript = e.transcript_path
      await write($)
      return next(e)
    }
    if (S.sid !== e.session_id) await changeSession($, e.session_id, e.cwd)
    S.transcript = e.transcript_path
    S.cwd = e.cwd || S.cwd
    S.mode = e.permission_mode ?? S.mode
    if (e.model) S.model = e.model
    S.started = await now($)
    S.state = 'idle'
    clearAlert()
    await stamp($, 'SessionStart')
    if (e.source === 'resume') await ensureDaemon($, 'resume')
    await write($)
    return next(e)
  })

  on('session.end', async ($, e, next) => {
    S.state = 'ended'
    await write($)
    return next(e)
  })

  on('turn.start', async ($, e, next) => {
    if (e.agentId) return next(e)
    await syncSession($)
    await syncAgents($)
    S.state = 'working'
    S.phase = 'thinking'
    S.tool = ''
    S.input = {}
    S.running.clear()
    S.ended = ''
    S.failure = ''
    clearAlert()
    await stamp($, 'UserPromptSubmit')
    S.auto = waking !== ''
    if (waking !== 'job') S.promptTs = S.ts      // a job's end carries on with what you asked for
    waking = ''
    await syncBranch($)
    await write($)
    if (shownTag !== undefined) void showTag($)     // the id may have changed under us
    return next(e)
  })

  on('prompt.submit', async ($, e, next) => {
    const own = e.origin.kind === 'task-notification'
    if (own) {
      for (const end of endsOf(e.text)) await endJob($, end.id, end.status)
      await write($)
    } else if (!S.topic && !e.command && !e.isMeta) {
      S.topic = topic(e.text)
    }
    // Claude answers the end of a job, or a timer, by itself. That is no sign
    // that you have seen anything.
    if (!e.turnId) waking = own ? 'job' : e.origin.kind === 'scheduled-trigger' ? 'timer' : ''
    return next(e)
  }).catch(($, e, next) => next(e))

  // The one thing hooks could never say: is he thinking, or talking?
  on('turn.step', async function* ($, e, next) {
    if (e.agentId) return yield* next(e)
    S.model = e.model || S.model
    if (e.effort !== undefined) S.effort = String(e.effort)
    for await (const chunk of next(e)) {
      const phase = chunk.kind === 'thinking' ? 'thinking'
        : chunk.kind === 'text' ? 'responding'
        : chunk.kind === 'tool' ? 'tool' : ''
      if (phase && phase !== S.phase && !S.running.size) {
        S.phase = phase
        void write($)
      }
      yield chunk
    }
  })

  on('turn.complete', async ($, e, next) => {
    if (e.agentId) {
      if (S.agents.delete(e.agentId)) await write($)
      return next(e)
    }
    S.state = e.isAborted ? 'idle' : 'jump'
    S.ended = e.reason
    S.phase = ''
    S.turns += 1
    if (e.reason === 'error') {
      S.state = 'error'
      // StopFailure, when it came first, said something more useful.
      if (S.alert !== 'session_failed') {
        const said = /^(api error|error|you've (hit|reached))/i.test(e.answer) ? e.answer : ''
        if (S.limit >= 100) S.failure = 'rate_limit'
        setAlert('session_failed', said || 'the turn ended in an error')
      }
    } else {
      clearAlert()
    }
    await stamp($, 'Stop')
    await write($)
    return next(e)
  })

  on('session.compact', async ($, e, next) => {
    if (e.agentId || e.trigger === 'precompute') return next(e)
    const was = { state: S.state, phase: S.phase, ts: S.ts }
    S.state = 'working'
    S.phase = 'compacting'
    await stamp($, 'PreCompact')
    await write($)
    try {
      return await next(e)
    } finally {
      if (S.phase === 'compacting') {          // unless something newer has its own say
        S.state = was.state
        S.phase = was.phase
        await stamp($, 'PostCompact')
        // Tidying up is not a turn: a finished one keeps the time it finished,
        // or he would celebrate it all over again.
        if (was.state !== 'working') S.ts = was.ts
      }
      await write($)
    }
  }).catch(($, e, next) => next(e))

  on('session.measure', async ($, e, next) => {
    S.context = e.context.tokens ?? S.context
    S.window = e.context.window || S.window
    if (e.cost) S.cost = e.cost.usd
    S.limit = Math.max(0, ...e.rateLimits.map(w => w.percentUsed))
    S.limits = e.rateLimits.map(w => ({ kind: w.kind, used: w.percentUsed, resets: w.resetsAt ?? '' }))
    await write($)
    return next(e)
  })

  on('tool.call', async ($, e, next) => {
    const input = fields(argsOf(e))
    if (e.agentId) {
      const a = S.agents.get(e.agentId)
      if (a) {
        a.tool = `${e.tool} ${target(input)}`.trim().slice(0, 80)
        void write($)
      }
      return next(e)
    }
    // A question in the AskUserQuestion dialog: Claude's own, or any mod's
    // $.ui.ask (commit-guard's approve / task ID), which runs as this same
    // call. Neither raises a Notification, so this is the only place to see
    // that the person is being waited on. Raise it like a permission prompt,
    // and put back whatever call it interrupted once it is answered.
    if (e.tool === 'AskUserQuestion') {
      const outer = { tool: S.tool, input: S.input, phase: S.phase }
      const qs = (argsOf(e) as { questions?: { question?: string }[] }).questions
      setAlert('elicitation_dialog', qs?.[0]?.question || 'Claude has a question for you')
      await stamp($, 'Notification')
      await write($)
      try {
        return await next(e)
      } finally {
        if (S.alert === 'elicitation_dialog') clearAlert()
        Object.assign(S, outer)
        await stamp($, 'PostToolUse')
        await write($)
      }
    }
    // Calls run side by side. He shows the newest one still going, and only
    // goes back to thinking once the last of them is done.
    const key = `${++calls}`
    S.running.set(key, { tool: e.tool, input })
    S.state = 'working'
    showRunning()
    // One call starting says nothing about a prompt still open for another.
    if (!waitingAlert) clearAlert()
    await stamp($, 'PreToolUse')
    await write($)
    try {
      const r = await next(e)
      if (r.isError && !next.signal.aborted && !REFUSED.test(r.text ?? '')) {
        setAlert('tool_failed', `${e.tool} failed${r.text ? `: ${r.text}` : ''}`)
        S.failed = { tool: e.tool, input, at: await now($) }
      } else if (r.deny === undefined && !r.isError) {
        S.last = { tool: e.tool, input, ok: true, at: await now($) }
        const job = jobOf(e.tool, argsOf(e), r.result)
        if (job) S.jobs.set(job.id, { ...job, since: await now($) })
        const stopped = e.tool === 'TaskStop' ? (argsOf(e) as Json) : {}
        await endJob($, String(stopped.task_id ?? stopped.shell_id ?? ''), 'killed')
      }
      return r
    } finally {
      S.running.delete(key)
      showRunning()
      await stamp($, 'PostToolUse')
      await write($)
    }
  }).catch(($, e, next) => next(e))

  // The guard, off unless you turn it on: it can only ever say no.
  on('tool.check', async ($, e, next) => {
    const verdict = await next(e)
    if (!guard || !e.tool_use_id) return verdict        // no id: a query, not a call
    const hit = guardHit(e.tool, e.input)
    if (!hit) return verdict
    return { decision: 'deny' as const, reason: `claude-buddy guard blocked ${hit}. Ask the user to run /buddy guard off if it is intended.` }
  }).catch(($, e, next) => next(e))                  // fail open: the engine's own verdict

  // The engine's own word for "stuck until you act". `dialog open` is left out:
  // that is you, in /config or the like.
  on('session.state', async ($, e, next) => {
    const wait = e.status === 'waiting' ? WAITS[e.waitingFor ?? ''] : undefined
    if (wait && S.alert !== 'elicitation_dialog') {
      setAlert(wait[0], wait[1])
      waitingAlert = true
      await write($)
    } else if (!wait && waitingAlert) {
      waitingAlert = false
      if (S.alert === 'permission_prompt' || S.alert === 'elicitation_dialog') {
        clearAlert()
        await write($)
      }
    }
    return next(e)
  })

  on('agent.spawn', async ($, e, next) => {
    const r = await next(e)
    if (r.agentId) {
      S.agents.set(r.agentId, {
        id: r.agentId, type: e.subagentType, description: e.description.slice(0, 80),
        since: await now($), tool: '',
      })
      await write($)
    }
    return r
  }).catch(($, e, next) => next(e))

  on('classic.SubagentStop', async ($, e, next) => {
    if (S.agents.delete(e.agent_id)) await write($)
    return next(e)
  })

  // Only notifications that mean "I am stuck until you act" are alerts. The
  // end-of-turn "waiting for your input" is Claude being done, not blocked -
  // the jump already said so - and badging it made every finished turn look
  // like a problem.
  const BLOCKING = new Set(['permission_prompt', 'elicitation_dialog'])
  on('classic.Notification', async ($, e, next) => {
    if (BLOCKING.has(e.notification_type)) {
      setAlert(e.notification_type || 'notification', e.message)
      await stamp($, 'Notification')
      await write($)
    }
    return next(e)
  })

  on('classic.PermissionDenied', async ($, e, next) => {
    clearAlert()
    await write($)
    return next(e)
  })

  on('classic.PostToolUseFailure', async ($, e, next) => {
    if (!e.is_interrupt && !e.agent_id) {
      setAlert('tool_failed', `${e.tool_name} failed${e.error ? `: ${e.error}` : ''}`)
      await write($)
    }
    return next(e)
  })

  // Plan mode shows the moment you switch to it. The hook inputs have a
  // permission_mode too, but it is optional and in practice left out.
  on('state.set', { plugin: 'engine', key: 'mode' }, async ($, e, next) => {
    const r = await next(e)
    S.mode = typeof e.value === 'string' ? e.value : S.mode
    await write($)
    return r
  }).catch(($, e, next) => next(e))

  on('classic.Stop', async ($, e, next) => {
    if (!e.agent_id) {
      S.tasks = (e.background_tasks ?? []).length
      await write($)
    }
    return next(e)
  })

  on('classic.StopFailure', async ($, e, next) => {
    S.state = 'error'
    S.failure = e.error
    setAlert('session_failed', String(e.error_details || e.error || 'the session failed'))
    await stamp($, 'StopFailure')
    await write($)
    return next(e)
  })

  // ------------------------------------------------------------- /buddy
  on('command.run', { command: 'buddy' }, async ($, e) => {
    const [verb = '', arg = ''] = e.args.trim().split(/\s+/)
    if (verb === 'guard' && (arg === 'on' || arg === 'off')) {
      guard = arg === 'on'
      await $.store.set('guard', guard)
      return { text: `claude-buddy guard is ${arg}.` }
    }
    if (verb === 'name') {
      const name = e.args.trim().slice(verb.length).replace(/\s+/g, ' ').trim().slice(0, 24)
      await giveName($, name)
      return { text: name ? `This session is "${name}" now.` : 'Back to the folder name.' }
    }
    if (verb === 'start') {
      await ensureDaemon($, 'startup')
      return { text: buddyDir ? 'Started the buddy (or he was already up).' : 'Could not find guy.py. Set CLAUDE_BUDDY_DIR.' }
    }
    if (verb === 'wave') {
      const r = await call($, '/cue', { cue: 'wave' }, ASK_MS)
      return { text: r ? '👋' : 'The buddy is not running.' }
    }
    await refreshReachable($)
    return { text: statusText() }
  })
}
