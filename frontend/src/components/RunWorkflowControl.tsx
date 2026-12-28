import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { apiRequest } from '../api/client'
import type { ExecutionSummary } from '../executions/types'
import { parseExecutionInput } from '../executions/utils'

const runnableRoles = ['owner', 'administrator', 'operator']

export function RunWorkflowControl({
  workspaceId,
  workflowId,
  versionNumber,
  role,
}: {
  workspaceId: string
  workflowId: string
  versionNumber: number | null
  role: string
}) {
  const navigate = useNavigate()
  const [input, setInput] = useState('{}')
  const [error, setError] = useState('')
  const [running, setRunning] = useState(false)

  if (versionNumber === null || !runnableRoles.includes(role)) return null

  async function runWorkflow() {
    const parsed = parseExecutionInput(input)
    if (parsed.error || !parsed.value) {
      setError(parsed.error ?? 'Input must be a JSON object.')
      return
    }
    setRunning(true)
    setError('')
    try {
      const execution = await apiRequest<ExecutionSummary>(
        `/workspaces/${workspaceId}/workflows/${workflowId}/executions`,
        {
          method: 'POST',
          headers: { 'Idempotency-Key': crypto.randomUUID() },
          body: JSON.stringify({ version_number: versionNumber, input: parsed.value }),
        },
      )
      navigate(`/workspaces/${workspaceId}/workflows/${workflowId}/executions/${execution.id}`)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not start workflow')
    } finally {
      setRunning(false)
    }
  }

  return (
    <div className="run-workflow-control">
      <label>Run input (JSON object)
        <textarea aria-label="Run input (JSON object)" rows={2} value={input}
          onChange={(event) => setInput(event.target.value)} />
      </label>
      <button className="primary-button compact-button" disabled={running} onClick={() => void runWorkflow()}>
        {running ? 'Starting…' : 'Run workflow'}
      </button>
      {error && <p className="error-banner" role="alert">{error}</p>}
    </div>
  )
}
