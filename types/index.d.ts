export type TestState =
  | 'waiting'
  | 'running'
  | 'passed'
  | 'failed'
  | 'xfail'
  | 'xpass'
  | 'skipped'

export type TestRow = {
  id: string
  state: TestState
  seconds?: number
  message?: string
}

export type RunView = {
  run: string
  label: string
  project: string
  version: string
  tests: TestRow[]
  notes: string[]
  /** Set once the run has finished. */
  exit?: number
  seconds?: number
}

declare module 'claude-code' {
  interface PluginState {
    'ha-autotest': {
      view: Shaped<RunView | null>
      /** Status file to follow; empty follows the latest run. */
      follow: Shaped<string>
    }
  }
}
