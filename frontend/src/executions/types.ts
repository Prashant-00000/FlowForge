export type ExecutionStatus = 'pending' | 'running' | 'paused' | 'succeeded' | 'failed' | 'cancelled'

export type NodeExecutionStatus =
  | 'pending'
  | 'ready'
  | 'running'
  | 'succeeded'
  | 'failed'
  | 'skipped'
  | 'cancelled'

export type ExecutionSummary = {
  id: string
  workspace_id: string
  workflow_id: string
  workflow_name: string
  workflow_version_id: string
  version_number: number
  status: ExecutionStatus
  trigger_type: string
  input: Record<string, unknown>
  output: unknown
  error_category: string | null
  error_message: string | null
  created_at: string
  started_at: string | null
  completed_at: string | null
  duration_ms: number | null
  cancellation_requested: boolean
}

export type ExecutionDetail = ExecutionSummary & {
  nodes: NodeExecution[]
}

export type NodeExecution = {
  id: string
  execution_id: string
  node_key: string
  node_type: string
  status: NodeExecutionStatus
  attempt_number: number
  input: unknown
  output: unknown
  error_category: string | null
  error_message: string | null
  started_at: string | null
  completed_at: string | null
  duration_ms: number | null
}

export type ExecutionEvent = {
  id: string
  execution_id: string
  node_execution_id: string | null
  node_key: string | null
  event_type: string
  status: string | null
  message: string
  metadata: Record<string, unknown>
  occurred_at: string
}

export type ExecutionPage = {
  items: ExecutionSummary[]
  total: number
  limit: number
  offset: number
}

export type ExecutionOutput = {
  output: unknown
  status: ExecutionStatus
}
