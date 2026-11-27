import { expect, mock, test } from 'claude-code/testing'

import { projectOf, statusFile } from '../hooks/paths'
import { parseStatus } from '../hooks/status'

const lines = (...rows: object[]) => rows.map(row => JSON.stringify(row)).join('\n')

const STARTED = lines(
  { type: 'run', run: '1', project: 'demo', label: '', version: 'Home Assistant X' },
  { type: 'collected', tests: ['tests/t.py::test_a', 'tests/t.py::test_b', 'tests/t.py::test_c'] },
  { type: 'test', id: 'tests/t.py::test_a', state: 'passed', seconds: 0.4, message: '' },
  { type: 'test', id: 'tests/t.py::test_b', state: 'running' },
)

const FINISHED = `${STARTED}\n${lines(
  { type: 'test', id: 'tests/t.py::test_b', state: 'failed', seconds: 1.2, message: 'heater still off' },
  { type: 'test', id: 'tests/t.py::test_c', state: 'xfail', seconds: 0.1, message: 'known gap' },
  { type: 'end', exit: 1, seconds: 3 },
)}\n`

const PANE = {
  plugin: 'ha-autotest',
  component: 'Pane',
  requestId: 'ha-autotest',
  props: {
    title: 'HA tests',
    isFocused: false,
    bodyColumns: 60,
    placement: 'dock',
    scroll: { offset: 0, bodyRows: 30 },
    view: {},
  },
} as const

test('the status file is read, a half-written line ignored', () => {
  const run = parseStatus(`${STARTED}\n{"type":"test","id":"tests/t.py::te`)

  expect(run?.tests.map(one => one.state)).toEqual(['passed', 'running', 'waiting'])
  expect(run?.exit).toBe(undefined)
  expect(parseStatus('')).toBe(null)
})

test('a new run replaces the one before', () => {
  const run = parseStatus(`${FINISHED}${lines({ type: 'run', run: '2', project: 'demo' })}`)

  expect(run?.run).toBe('2')
  expect(run?.tests).toEqual([])
})

test('the project is found in a test command, and nothing else', () => {
  expect(projectOf('python3 /x/engine/run.py test /my/project --compare-jumps')).toBe('/my/project')
  expect(projectOf('python3 "/x y/engine/run.py" test "/my project" 2>&1')).toBe('/my project')
  expect(projectOf('python3 engine/run.py build example --yes')).toBe(undefined)
  expect(projectOf('ls')).toBe(undefined)
  expect(statusFile('/my/project/')).toBe('/my/project/ha-autotest-results/status.jsonl')
  expect(statusFile('')).toBe('ha-autotest-results/status.jsonl')
})

test('the pane shows each test with its state, on every surface', async ($, on) => {
  on('command.register', () => ({ value: { command: 'ha-autotest' } }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('fs.exists', () => ({ value: true }))
  on('fs.read', () => ({ value: FINISHED }))

  await $.command.run({
    command: 'ha-autotest',
    args: '/my/project',
    origin: { kind: 'composer' },
    presentation: { isFullscreen: true, columns: 160 },
  })

  for (const surface of ['terminal', 'desktop', 'vscode', 'mobile'] as const) {
    const ui = await $.ui.mount({ ...PANE, surface })

    expect((await ui.find({ type: 'Text', text: /test_a/ }))?.text).toMatch(/OK/)
    expect((await ui.find({ type: 'Text', text: /test_b/ }))?.text).toMatch(/failed/)
    expect((await ui.find({ type: 'Text', text: /test_c/ }))?.text).toMatch(/expected failure/)
    expect(await ui.find({ type: 'Text', text: /heater still off/ })).toBeDefined()
    expect(await ui.find({ type: 'Text', text: /Run failed/ })).toBeDefined()
    await ui.unmount()
  }
})

test('a run in progress updates the pane by itself and opens it once', async ($, on) => {
  const clock = mock.clock(on)
  let content = STARTED
  const opened: string[] = []
  on('command.register', () => ({ value: { command: 'ha-autotest' } }))
  on('ui.open', (_, e) => {
    opened.push(e.id)
    return { value: { isPlaced: true } }
  })
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('tool.call', () => ({ result: {} }))
  on('fs.exists', () => ({ value: true }))
  on('fs.read', () => ({ value: content }))

  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  await $.tool.call({ tool: 'Bash', command: 'python3 /p/engine/run.py test /my/project' })
  await clock.advance(1000)

  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect((await ui.find({ type: 'Text', text: /test_b/ }))?.text).toMatch(/running/)

  content = FINISHED
  await clock.advance(2000)
  expect((await ui.find({ type: 'Text', text: /test_b/ }))?.text).toMatch(/failed/)
  expect(opened).toEqual(['ha-autotest'])
  await ui.unmount()
})

test('with no project named, the newest results in the folder are shown', async ($, on) => {
  const clock = mock.clock(on)
  const files: Record<string, [number, string]> = {
    'old/ha-autotest-results/status.jsonl': [1, STARTED],
    'new/ha-autotest-results/status.jsonl': [2, FINISHED],
  }
  const find = (path: string) =>
    Object.entries(files).find(([name]) => path.endsWith(name))?.[1]
  on('command.register', () => ({ value: { command: 'ha-autotest' } }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('fs.list', () => ({
    value: ['old', 'new'].map(name => ({
      name,
      kind: 'dir' as const,
      size: 0,
      mtimeMs: 0,
      isLink: false,
    })),
  }))
  on('fs.exists', (_, e) => ({ value: find(e.path) !== undefined }))
  on('fs.stat', (_, e) => ({
    value: { kind: 'file', size: 1, mtimeMs: find(e.path)![0], isLink: false },
  }))
  on('fs.read', (_, e) => ({ value: find(e.path)![1] }))

  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  await clock.advance(1000)

  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  expect(await ui.find({ type: 'Text', text: /Run failed/ })).toBeDefined()
  await ui.unmount()
})
