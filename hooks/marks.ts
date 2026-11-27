// How each test state looks. Every state has a word, so colour is never the only cue.
import type { TestState } from '../types'

export type ThemeMark = {
  sign: string
  word: string
  color: 'success' | 'error' | 'warning' | 'suggestion' | 'inactive'
}

export const MARKS: Record<TestState, ThemeMark> = {
  passed: { sign: '✓', word: 'OK', color: 'success' },
  failed: { sign: '✗', word: 'failed', color: 'error' },
  xfail: { sign: '◇', word: 'expected failure', color: 'warning' },
  xpass: { sign: '!', word: 'unexpected pass', color: 'warning' },
  running: { sign: '●', word: 'running', color: 'suggestion' },
  waiting: { sign: '○', word: 'waiting', color: 'inactive' },
  skipped: { sign: '–', word: 'skipped', color: 'inactive' },
}
