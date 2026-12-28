import type { ExecutionStatus } from './types'

export const terminalExecutionStatuses: ExecutionStatus[] = ['succeeded', 'failed', 'cancelled']

export function isTerminalExecutionStatus(status: ExecutionStatus): boolean {
  return terminalExecutionStatuses.includes(status)
}

export function parseExecutionInput(raw: string): { value?: Record<string, unknown>; error?: string } {
  let parsed: unknown
  try {
    parsed = JSON.parse(raw)
  } catch {
    return { error: 'Input must be valid JSON.' }
  }
  if (parsed === null || Array.isArray(parsed) || typeof parsed !== 'object') {
    return { error: 'Input must be a JSON object.' }
  }
  return { value: parsed as Record<string, unknown> }
}
