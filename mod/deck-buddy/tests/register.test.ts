import { expect, mock, test } from 'claude-code/testing'

// The mod against the engine, with a buddy that is only a few answers. What is
// checked is the session file, because that is all the daemon ever sees.

type Doc = {
  state: string; phase: string; tool: string; alert: string; session_started: number
}

function world(on: any, buddy: (path: string, body: any) => unknown = () => null) {
  const files = new Map<string, string>()
  mock.env(on, { HOME: '/home/t' })
  mock.store(on)
  const clock = mock.clock(on)
  on('session.start', (_: unknown, e: any) => ({ cwd: e.cwd }))
  const engine = { branch: 'main' as string | null, asked: [] as { role: 'user'; text: string; toolUses: [] }[], sid: 's1', agents: [] as any[], surfaces: [] as string[] }
  on('session.id', () => ({ value: engine.sid }))
  on('session.surfaces', () => ({ value: engine.surfaces as any }))
  on('session.messages', () => ({ value: engine.asked }))
  on('vcs.detect', () => (engine.branch === null ? null : {
    vcs: 'git', root: '/w', mainRoot: null, revision: null, branch: engine.branch, defaultBranch: null, remote: null }))
  on('agent.list', () => ({ value: engine.agents }))
  on('command.register', () => ({ value: { command: 'buddy' } }))
  on('process.run', () => ({ value: { exitCode: 1, stdout: '', stderr: '' } }))
  on('fs.stat', () => ({ deny: 'none' }))
  on('fs.read', () => ({ deny: 'none' }))
  on('fs.exists', () => ({ value: false }))
  on('fs.write', (_: unknown, e: any) => { files.set(e.path, e.data ?? e.content ?? e.text); return { value: undefined } })
  on('fs.rename', (_: unknown, e: any) => {
    files.set(e.to, files.get(e.from) ?? ''); files.delete(e.from)
    return { value: undefined }
  })
  const said: (string | undefined)[] = []
  on('ui.status', (_: unknown, e: any) => { said.push(e.text); return { value: undefined } })
  on('http.fetch', async (_: unknown, e: any) => {
    const out = await buddy(new URL(e.url).pathname, JSON.parse(e.body ?? e.init?.body ?? '{}'))
    return { value: { ok: out !== null, status: out === null ? 500 : 200, headers: {}, text: JSON.stringify(out) } }
  })
  const doc = (): Doc => JSON.parse(files.get('/home/t/.deck-guy/sessions/s1.json') ?? '{}')
  return { files, doc, clock, said, engine }
}

const start = ($: any) => $.session.start({ cwd: '/w', surface: 'terminal', isInteractive: false })
// The host answers across real turns of its loop, so wait for the thing itself.
const until = async (ready: () => unknown) => {
  for (let i = 0; i < 20_000; i++) { if (ready()) return; await Promise.resolve() }
  throw new Error(`never: ${ready}`)
}

test('the session file is renamed into place, never half written', async ($, on) => {
  const w = world(on)
  await start($)
  expect([...w.files.keys()]).toEqual(['/home/t/.deck-guy/sessions/s1.json'])
  expect(w.doc().state).toBe('idle')
})

test('side by side calls: he keeps working until the last one is done', async ($, on) => {
  const w = world(on)
  const done: Record<string, () => void> = {}
  on('tool.call', async (_, e: any) => {
    await new Promise<void>(r => { done[e.tool] = r })
    return { result: {} }
  })
  await start($)
  const slow = $.tool.call({ tool: 'Bash', command: 'make' })
  await until(() => done.Bash)
  const quick = $.tool.call({ tool: 'Read', file_path: '/a' })
  await until(() => done.Read)
  expect([w.doc().tool, w.doc().phase]).toEqual(['Read', 'tool'])
  done.Read!()
  await quick
  expect([w.doc().tool, w.doc().phase]).toEqual(['Bash', 'tool'])
  done.Bash!()
  await slow
  expect(w.doc().phase).toBe('thinking')
})

test('compaction shows as work and does not restart the session', async ($, on) => {
  const w = world(on)
  let during = ''
  const said = [{ role: 'user' as const, text: 'hi', toolUses: [] }]
  on('session.compact', () => { during = w.doc().phase; return { messages: said } })
  on('classic.SessionStart', () => ({}))
  await w.clock.advance(5_000)
  await start($)
  const before = w.doc().session_started
  await w.clock.advance(60_000)
  await $.session.compact({ trigger: 'auto', messages: said } as any)
  await $.classic.SessionStart({ source: 'compact', session_id: 's1' } as any)
  expect(during).toBe('compacting')
  expect(w.doc().session_started).toBe(before)
})

test('the guard says no to a risky call, and nothing at all when it is off', async ($, on) => {
  world(on)
  on('tool.check', () => ({ decision: 'ask' }) as any)
  on('command.run', () => ({ text: '' }) as any)
  await start($)
  const verdict = async (command: string) => {
    const r = await ($ as any).tool.check({ tool: 'Bash', input: { command }, tool_use_id: 't1' })
    return r.decision
  }
  expect(await verdict('rm -rf x')).toBe('ask')
  await ($ as any).command.run({ command: 'buddy', args: 'guard on' })
  expect(await verdict('rm -rf x')).toBe('deny')
  expect(await verdict('ls')).toBe('ask')            // it never says yes for you
})

test('one call starting does not hide a prompt still open for another', async ($, on) => {
  const w = world(on)
  on('session.state', (_: unknown, e: any) => ({ status: e.status }))
  on('tool.call', () => ({ result: {} }))
  await start($)
  await ($ as any).session.state({ status: 'waiting', waitingFor: 'permission prompt' })
  await $.tool.call({ tool: 'Read', file_path: '/a' })
  expect(w.doc().alert).toBe('permission_prompt')
  await ($ as any).session.state({ status: 'busy' })
  expect(w.doc().alert).toBe('')
})

test('how a step and a turn ended both reach the session file', async ($, on) => {
  const w = world(on)
  const of = () => w.doc() as any
  on('tool.call', (_, e: any) => e.command === 'false'
    ? { result: {}, isError: true, text: 'exit 1' } as any : { result: {} })
  on('classic.Stop', () => ({}))
  on('classic.StopFailure', () => ({}))
  await w.clock.advance(5_000)
  await start($)
  await $.tool.call({ tool: 'Bash', command: 'npm test' })
  expect([of().last.input.command, of().last.ok]).toEqual(['npm test', true])
  await $.tool.call({ tool: 'Bash', command: 'false' })
  expect(of().last.input.command).toBe('npm test')
  expect([of().alert, of().alert_msg]).toEqual(['tool_failed', 'Bash failed: exit 1'])
  expect(of().failed.input.command).toBe('false')

  await $.classic.Stop({ background_tasks: [{ id: '1' }] } as any)
  expect(of().background).toBe(1)
  await $.classic.StopFailure({ error: 'rate_limit' } as any)
  expect([of().state, of().failure]).toEqual(['error', 'rate_limit'])
})

test('the session wears the name and colour he gave it, and drops them when he is gone', async ($, on) => {
  let up = true
  const asked: any[] = []
  const w = world(on, (path, body) => {
    if (path !== '/tag' || !up) return null
    asked.push(body)
    return { ok: true, name: 'api #2', dot: '🟢' }
  })
  await $.session.start({ cwd: '/w', surface: 'terminal', isInteractive: true } as any)
  expect(w.said).toEqual([])                          // he has not read our file yet
  await w.clock.advance(2_000)
  await until(() => w.said.length === 1)
  expect([w.said[0], asked[0].session_id]).toEqual(['🟢 api #2', 's1'])
  await w.clock.advance(15_000)
  await until(() => asked.length >= 2)
  expect(w.said.length).toBe(1)                       // the same again is not news
  up = false
  await w.clock.advance(15_000)
  await until(() => w.said.length === 2)
  expect(w.said[1]).toBe(undefined)
})

const agent = (id: string, status: string) =>
  ({ id, status, type: 'web-fetch', description: 'prices', kind: 'local_agent', task: status })

test('helpers are the ones the engine says are at work, even when an end goes unheard', async ($, on) => {
  const w = world(on)
  const of = () => (w.doc() as any).agents.map((a: any) => a.id)
  w.engine.agents = [agent('a1', 'running'), agent('a2', 'completed')]
  await start($)                                    // a reload in the middle of a task
  expect(of()).toEqual(['a1'])
  w.engine.agents = [agent('a1', 'completed'), agent('a2', 'completed')]
  await w.clock.advance(15_000)
  await until(() => of().length === 0)
})

test('what tells it from its neighbour: branch, topic, and the name you give it', async ($, on) => {
  const w = world(on)
  const of = () => w.doc() as any
  w.engine.asked = [{ role: 'user', text: 'ok do it', toolUses: [] }, { role: 'user', text: 'Please fix the login bug', toolUses: [] }]
  await start($)
  expect([of().branch, of().topic, of().given]).toEqual(['main', 'fix login bug', ''])
  await $.command.run({ command: 'buddy', args: 'name  my   payments ' } as any)
  expect(of().given).toBe('my payments')
  w.engine.sid = 's2'
  await w.clock.advance(15_000)
  const s2 = () => JSON.parse(w.files.get('/home/t/.deck-guy/sessions/s2.json') ?? '{}')
  await until(() => s2().state)
  expect(s2().given).toBe('')                       // the name was that session's
  w.engine.sid = 's1'
  await w.clock.advance(15_000)
  await until(() => of().state === 'idle')
  expect(of().given).toBe('my payments')
  await $.command.run({ command: 'buddy', args: 'name' } as any)
  expect(of().given).toBe('')
})

const notice = (id: string, status: string) =>
  `<task-notification>\n<task-id>${id}</task-id>\n<status>${status}</status>\n<summary>x</summary>\n</task-notification>`

test('background jobs: there from the call, gone at the notice, and nobody has looked', async ($, on) => {
  const w = world(on)
  const of = () => w.doc() as any
  let next = 'j1'
  on('tool.call', (_, e: any) => ({ result: e.tool === 'Bash' ? { stdout: '', backgroundTaskId: next } : {} }) as any)
  on('prompt.submit', (_: unknown, e: any) => ({ text: e.text }))
  on('turn.start', (_: unknown, e: any) => ({ turnId: e.turnId }) as any)
  await start($)
  const run = async (origin: string, text: string) => {
    await $.prompt.submit({ text, wait: false, origin: { kind: origin } } as any)
    await $.turn.start({ text, turnId: 't' } as any)
  }
  await w.clock.advance(5_000)
  await run('composer', 'Build the web shop')
  const asked = of().prompt_ts
  await $.tool.call({ tool: 'Bash', command: 'npm run build', run_in_background: true } as any)
  expect([of().background, of().jobs[0].command, of().auto]).toEqual([1, 'npm run build', false])
  next = 'j2'
  await $.tool.call({ tool: 'Bash', command: 'npm run dev', run_in_background: true } as any)
  await $.tool.call({ tool: 'TaskStop', task_id: 'j2' } as any)
  expect(of().jobs.map((j: any) => j.id)).toEqual(['j1'])
  await w.clock.advance(5_000)
  await run('task-notification', notice('j1', 'failed'))
  expect([of().background, of().auto, of().prompt_ts]).toEqual([0, true, asked])
  expect(of().ended_jobs.map((j: any) => [j.id, j.status])).toEqual([['j2', 'killed'], ['j1', 'failed']])
  await run('composer', 'thanks')
  expect(of().auto).toBe(false)
})

test('changing session leaves nobody behind', async ($, on) => {
  const w = world(on)
  const of = (sid: string) => JSON.parse(w.files.get(`/home/t/.deck-guy/sessions/${sid}.json`) ?? '{}')
  await start($)
  w.engine.sid = 's2'                               // /resume, before anything is typed
  await w.clock.advance(15_000)
  await until(() => of('s2').state)
  expect([of('s1').state, of('s2').state]).toEqual(['ended', 'idle'])
})

test('a run with no window gets no creature until something shows it', async ($, on) => {
  const w = world(on)
  await $.session.start({ cwd: '/w', surface: null, isInteractive: false } as any)
  await w.clock.advance(15_000)
  expect(w.files.size).toBe(0)
  w.engine.surfaces = ['desktop']
  await w.clock.advance(15_000)
  await until(() => w.files.size === 1)
})

test('being waited on comes from the engine, with no classic hook', async ($, on) => {
  const w = world(on)
  const state = (status: string, waitingFor?: string) =>
    ($ as any).session.state({ status, ...(waitingFor ? { waitingFor } : {}) })
  on('session.state', (_: unknown, e: any) => ({ status: e.status }))
  await start($)
  await state('waiting', 'permission prompt')
  expect(w.doc().alert).toBe('permission_prompt')
  await state('busy')
  expect(w.doc().alert).toBe('')
  await state('waiting', 'input needed')
  expect(w.doc().alert).toBe('elicitation_dialog')
  await state('idle')
  await state('waiting', 'dialog open')
  expect(w.doc().alert).toBe('')
})

test('saying no to a call is not a failure of it', async ($, on) => {
  const w = world(on)
  on('tool.call', () => ({ result: {}, isError: true, text: "The user doesn't want to proceed with this tool use." }) as any)
  await start($)
  await $.tool.call({ tool: 'Bash', command: 'x' })
  expect(w.doc().alert).toBe('')
})

test('tidying up after a finished turn does not finish it again', async ($, on) => {
  const w = world(on)
  const of = () => w.doc() as any
  const said = [{ role: 'user' as const, text: 'hi', toolUses: [] }]
  on('session.compact', () => ({ messages: said }))
  on('classic.StopFailure', () => ({}))
  await w.clock.advance(5_000)
  await start($)
  await $.classic.StopFailure({ error: 'overloaded' } as any)
  const ended = of().ts
  await w.clock.advance(60_000)
  await $.session.compact({ trigger: 'manual', messages: said } as any)
  expect([of().state, of().phase, of().ts]).toEqual(['error', '', ended])
})

test('a /clear heard from the classic hook starts with a clean slate too', async ($, on) => {
  const w = world(on)
  const of = (sid: string) => JSON.parse(w.files.get(`/home/t/.deck-guy/sessions/${sid}.json`) ?? '{}')
  on('classic.SessionStart', () => ({}))
  on('tool.call', () => ({ result: {} }))
  w.engine.asked = [{ role: 'user', text: 'Please fix the login bug', toolUses: [] }]
  await start($)
  await $.command.run({ command: 'buddy', args: 'name payments' } as any)
  await $.tool.call({ tool: 'Bash', command: 'npm test' })
  expect([of('s1').topic, of('s1').given]).toEqual(['fix login bug', 'payments'])
  w.engine.sid = 's2'
  w.engine.asked = []
  await $.classic.SessionStart({ source: 'clear', session_id: 's2', cwd: '/w' } as any)
  expect(of('s1').state).toBe('ended')
  expect([of('s2').state, of('s2').topic, of('s2').given, of('s2').last, of('s2').tool]).toEqual(['idle', '', '', null, ''])
})
