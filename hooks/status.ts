// Reads the status file that engine/run.py writes: one JSON object per line.
import type { RunView, TestState } from '../types'

const STATES: readonly string[] = [
  'waiting',
  'running',
  'passed',
  'failed',
  'xfail',
  'xpass',
  'skipped',
]

const text = (value: unknown): string =>
  typeof value === 'string' ? value : ''

/** The run a status file describes, or null while it holds none. */
export function parseStatus(content: string): RunView | null {
  let view: RunView | null = null

  for (const line of content.split('\n')) {
    let row: Record<string, unknown>
    try {
      row = JSON.parse(line)
    } catch {
      continue // an empty line, or one still being written
    }
    if (row?.type === 'run') {
      view = {
        run: text(row.run),
        label: text(row.label),
        project: text(row.project),
        version: text(row.version),
        tests: [],
        notes: [],
      }
    }
    if (!view) continue

    if (row.type === 'collected' && Array.isArray(row.tests)) {
      for (const id of row.tests.map(text)) {
        if (!view.tests.some(test => test.id === id)) {
          view.tests.push({ id, state: 'waiting' })
        }
      }
    } else if (row.type === 'test' && STATES.includes(text(row.state))) {
      const id = text(row.id)
      let test = view.tests.find(one => one.id === id)
      if (!test) {
        test = { id, state: 'waiting' }
        view.tests.push(test)
      }
      test.state = row.state as TestState
      if (typeof row.seconds === 'number') test.seconds = row.seconds
      if (text(row.message)) test.message = text(row.message)
    } else if (row.type === 'note') {
      view.notes.push(text(row.text))
    } else if (row.type === 'end') {
      view.exit = typeof row.exit === 'number' ? row.exit : 1
      if (typeof row.seconds === 'number') view.seconds = row.seconds
    }
  }

  return view
}
