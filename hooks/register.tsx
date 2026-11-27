import { atom, read, update } from 'claude-code'
import type { Register } from 'claude-code'

import type { TestState } from '../types'
import { MARKS } from './marks'
import type { ThemeMark } from './marks'
import { projectOf, statusFile } from './paths'
import { parseStatus } from './status'

const PANE = 'ha-autotest'
const TITLE = 'HA tests'
const HOUR = 3_600_000

const view = atom({ plugin: 'ha-autotest', key: 'view' } as const, null, {
  shape: 'view-1',
})
const follow = atom({ plugin: 'ha-autotest', key: 'follow' } as const, '', {
  shape: 'follow-1',
})

export const register: Register = on => {
  // The run whose pane was already opened, so closing it stays closed.
  let shown = ''

  on('session.start', async ($, e, next) => {
    await $.command.register({
      name: 'ha-autotest',
      description: 'Show Home Assistant test results in a side panel',
      argumentHint: '[project folder]',
    })

    $.clock.every(1000, () => {
      const refresh = async () => {
        let file = await read($, follow)
        if (!file) {
          // The newest results in the working folder or one folder below it.
          const folders = (await $.fs.list())
            .filter(entry => entry.kind === 'dir')
            .map(entry => entry.name)
          let newest = 0
          for (const folder of ['', ...folders]) {
            const candidate = statusFile(folder)
            if (!(await $.fs.exists(candidate))) continue
            const { mtimeMs } = await $.fs.stat(candidate)
            if (mtimeMs > newest) [newest, file] = [mtimeMs, candidate]
          }
        }
        if (!file || !(await $.fs.exists(file))) return
        const now = parseStatus(await $.fs.read(file))
        const before = await read($, view)
        if (JSON.stringify(now) === JSON.stringify(before)) return
        await update($, view, () => now)
        // A run in progress opens the pane once. One that never ended and is
        // over an hour old was cut off: leave it closed.
        const age = (await $.clock.now()) - Number(now?.run) * 1000
        if (now && now.exit === undefined && now.run !== shown && age < HOUR) {
          shown = now.run
          await $.ui.open({ id: PANE, title: TITLE })
        }
      }
      // A file that is being replaced is read again a second later.
      void refresh().catch(() => {})
    })

    return next(e)
  })

  // A test run that Claude starts is followed at once.
  on('tool.call', { tool: 'Bash' }, async ($, e, next) => {
    const project = projectOf(e.command)
    if (project !== undefined) {
      await update($, follow, () => statusFile(project))
    }

    return next(e)
  }).catch(($, e, next) => next(e)) // a broken pane never holds back a command

  on('command.run', { command: 'ha-autotest' }, async ($, e) => {
    const folder = e.args.trim()
    const file = folder ? statusFile(folder) : ''
    await update($, follow, () => file)
    await update($, view, () => null)
    if (file && (await $.fs.exists(file))) {
      const now = parseStatus(await $.fs.read(file))
      await update($, view, () => now)
    }
    await $.ui.open({ id: PANE, title: TITLE })

    return {
      text: folder
        ? `HA tests pane opened, following ${file}.`
        : 'HA tests pane opened, following the newest run here.',
    }
  })

  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    const { Box, Text, Progress } = $.ui.resolve(e)
    const run = await read($, view)

    if (!run) {
      return (
        <Box flexDirection="column">
          <Text dimColor>No test run yet.</Text>
        </Box>
      )
    }

    const count = (...states: TestState[]) =>
      run.tests.filter(test => states.includes(test.state)).length
    const total = run.tests.length
    const done = total - count('waiting', 'running')
    const summary = (Object.keys(MARKS) as TestState[])
      .filter(state => count(state) > 0)
      .map(state => `${count(state)} ${MARKS[state].word}`)
      .join(' · ')

    return (
      <Box flexDirection="column">
        <Text bold>
          {run.project}
          {run.label ? ` (${run.label})` : ''}
        </Text>
        <Text dimColor>{run.version}</Text>
        <Progress
          value={done}
          max={Math.max(1, total)}
          label={`${done} of ${total}`}
        />
        <Text>{summary || 'Collecting tests...'}</Text>
        {run.exit !== undefined && (
          <Text bold color={run.exit === 0 ? 'success' : 'error'}>
            {run.exit === 0 ? 'Run passed' : 'Run failed'}
            {run.seconds === undefined ? '' : ` in ${run.seconds.toFixed(0)} s`}
          </Text>
        )}
        <Box flexDirection="column" marginTop={1}>
          {run.tests.map(test => {
            const mark: ThemeMark = MARKS[test.state]
            const name = test.id.split('::').slice(1).join(' ') || test.id

            return (
              <Box flexDirection="column">
                <Text color={mark.color}>
                  {mark.sign} {mark.word}  {name}
                  {test.seconds === undefined
                    ? ''
                    : `  ${test.seconds.toFixed(1)} s`}
                </Text>
                {test.message !== undefined && test.state !== 'passed' && (
                  <Text dimColor>    {test.message}</Text>
                )}
              </Box>
            )
          })}
        </Box>
        {run.notes.map(note => (
          <Text color="warning">{note}</Text>
        ))}
      </Box>
    )
  })
}
