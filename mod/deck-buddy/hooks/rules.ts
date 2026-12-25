// What a call is, and what is risky about it.
//
// Pure functions, no `$`, so they are tested on their own (tests/rules.test.ts).
// The guard reads the call itself, never text shortened for display.

export type Json = Record<string, unknown>
export type Fields = { file_path: string; command: string; pattern: string; url: string; description: string }

const FIELD_MAX = 300        // chars per field in the session file: a label, never a decision

const text = (v: unknown): string => (typeof v === 'string' ? v : '')
const obj = (v: unknown): Json => (v && typeof v === 'object' ? (v as Json) : {})

export function short(v: unknown, max = FIELD_MAX): string {
  return text(v).slice(0, max)
}

/** The fields the daemon's `describe()` ranks, from any tool input. For display. */
export function fields(input: unknown): Fields {
  const i = obj(input)
  return {
    file_path: short(filePath(i)),
    command: short(i.command),
    pattern: short(i.pattern),
    url: short(i.url),
    description: short(i.description),
  }
}

function filePath(i: Json): string {
  return text(i.file_path) || text(i.notebook_path) || text(i.path)
}

export function target(f: Fields): string {
  return f.command || f.file_path || f.pattern || f.url || f.description || ''
}

// ----------------------------------------------------------------- the guard
const FILE_TOOLS = new Set(['Edit', 'Write', 'NotebookEdit'])
const GUARD_PATH = /(^|\/)(\.env(\.[\w-]+)?|id_(rsa|ed25519|ecdsa)(\.pub)?|\.netrc|credentials(\.json)?)$|(^|\/)\.ssh\//
const WHOLE: [RegExp, string][] = [
  [/\b(mkfs(\.\w+)?|wipefs)\b|\bdd\b[^|;&]*\bof=\/dev\//, 'writing a block device'],
  [/\bchmod\s+(-[a-zA-Z]+\s+)*0?777\b/, 'chmod 777'],
  [/\b(curl|wget)\b[^|]*\|\s*(sudo\s+)?(ba|z|da)?sh\b/, 'piping a download into a shell'],
]

/** Words of each simple command in a line. Quotes are dropped, not parsed: a
 * guard would rather look inside `bash -c "rm -rf x"` than trust the quoting. */
function commands(line: string): string[][] {
  return line.replace(/\\\r?\n/g, ' ').split(/[;|&\n(){}`]+/)
    .map(part => part.replace(/["'\\]/g, ' ').split(/\s+/).filter(Boolean))
}

const named = (word: string, name: string) => word === name || word.endsWith(`/${name}`)

/** Is a one-letter flag set, alone or in a cluster: `f` in `-rf`. */
function flag(words: string[], letters: string): boolean {
  return words.some(w => /^-[a-zA-Z]+$/.test(w) && [...letters].some(l => w.includes(l)))
}

function riskyRm(args: string[]): boolean {
  return (flag(args, 'rR') || args.includes('--recursive')) && (flag(args, 'f') || args.includes('--force'))
}

const GIT_VALUE_FLAGS = new Set(['-C', '-c', '--git-dir', '--work-tree', '--namespace', '--exec-path'])

function riskyGit(args: string[]): string {
  let i = 0
  while (i < args.length && args[i]!.startsWith('-')) i += GIT_VALUE_FLAGS.has(args[i]!) ? 2 : 1
  const rest = args.slice(i + 1)
  if (args[i] === 'push') {
    if (rest.includes('--force') || flag(rest, 'f') || rest.includes('--mirror') || rest.some(w => /^\+\S/.test(w))) {
      return 'git force push'
    }
  }
  if (args[i] === 'reset' && rest.includes('--hard')) return 'git reset --hard'
  if (args[i] === 'clean' && (flag(rest, 'f') || rest.includes('--force'))) return 'git clean -f'
  return ''
}

/** What the guard would call this, or ''. Reads the whole command. */
export function guardHit(tool: string, input: unknown): string {
  const i = obj(input)
  const command = text(i.command)
  if (tool === 'Bash' && command) {
    for (const words of commands(command)) {
      for (let n = 0; n < words.length; n++) {
        const args = words.slice(n + 1)
        if (named(words[n]!, 'rm') && riskyRm(args)) return 'rm -rf'
        if (named(words[n]!, 'find') && args.includes('-delete')) return 'find -delete'
        if (named(words[n]!, 'git')) {
          const hit = riskyGit(args)
          if (hit) return hit
        }
      }
    }
    for (const [re, what] of WHOLE) if (re.test(command)) return what
  }
  const path = filePath(i)
  if (FILE_TOOLS.has(tool) && GUARD_PATH.test(path)) return `editing ${path.split('/').pop()}`
  return ''
}
