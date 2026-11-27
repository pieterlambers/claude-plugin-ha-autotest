// Where the runner puts its status file, and which project a shell command tests.

export function statusFile(project: string): string {
  const folder = project.replace(/\/+$/, '')
  const file = 'ha-autotest-results/status.jsonl'

  return folder === '' || folder === '.' ? file : `${folder}/${file}`
}

/** The project folder in `… engine/run.py test <folder> …`, if the command runs one. */
export function projectOf(command: string): string | undefined {
  const found = /engine\/run\.py["']?\s+test\s+(?:"([^"]+)"|'([^']+)'|([^\s;&|-][^\s;&|]*))/.exec(
    command,
  )

  return found ? (found[1] ?? found[2] ?? found[3]) : undefined
}
