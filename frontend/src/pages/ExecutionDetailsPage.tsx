import { useCallback, useEffect, useRef, useState } from 'react'
import {
  Background,
  Controls,
  ReactFlow,
} from '@xyflow/react'
import type { Node, NodeProps } from '@xyflow/react'
import { Link, useParams } from 'react-router-dom'
import { apiRequest } from '../api/client'
import type {
  ExecutionEvent,
  ExecutionDetail,
  ExecutionOutput,
  ExecutionStatus,
  ExecutionSummary,
  NodeExecution,
} from '../executions/types'
import { isTerminalExecutionStatus } from '../executions/utils'
import type { WorkflowGraphEdge, WorkflowGraphNode, WorkflowVersion } from '../workflows/types'
import '@xyflow/react/dist/style.css'

type Workspace = { role: string }
type ExecutionNodeData = {
  label: string
  status: string
  output: unknown
  error: string | null
}
type ExecutionFlowNode = Node<ExecutionNodeData>

export function ExecutionNodeView({ data }: NodeProps<ExecutionFlowNode>) {
  return <ExecutionNodeCard data={data} />
}

export function ExecutionNodeCard({ data }: { data: ExecutionNodeData }) {
  return (
    <div className={`execution-node execution-node-${data.status}`}>
      <strong>{data.label}</strong>
      <span className={`status-pill status-${data.status}`}>{data.status}</span>
      {data.error && <p className="execution-node-error" role="alert">{data.error}</p>}
    </div>
  )
}

function pretty(value: unknown): string {
  return value === undefined ? '—' : JSON.stringify(value, null, 2)
}

export function ExecutionDetailsPage() {
  const { workspaceId = '', workflowId = '', executionId = '' } = useParams()
  const root = `/workspaces/${workspaceId}/workflows/${workflowId}/executions/${executionId}`
  const [workspace, setWorkspace] = useState<Workspace | null>(null)
  const [execution, setExecution] = useState<ExecutionSummary | null>(null)
  const [nodes, setNodes] = useState<NodeExecution[]>([])
  const [events, setEvents] = useState<ExecutionEvent[]>([])
  const [graphNodes, setGraphNodes] = useState<WorkflowGraphNode[]>([])
  const [graphEdges, setGraphEdges] = useState<WorkflowGraphEdge[]>([])
  const [finalOutput, setFinalOutput] = useState<unknown>(undefined)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [graphError, setGraphError] = useState('')
  const [cancelError, setCancelError] = useState('')
  const [cancelling, setCancelling] = useState(false)
  const statusRef = useRef<ExecutionStatus | null>(null)
  const canCancel = ['owner', 'administrator', 'operator'].includes(workspace?.role ?? '')

  const refresh = useCallback(async (active?: () => boolean) => {
    const [result, eventResults] = await Promise.all([
      apiRequest<ExecutionDetail>(root),
      apiRequest<ExecutionEvent[]>(`${root}/events`),
    ])
    if (active && !active()) return
    statusRef.current = result.status
    setExecution(result)
    setNodes(result.nodes ?? [])
    setEvents(eventResults)
    if (isTerminalExecutionStatus(result.status)) {
      const output = await apiRequest<ExecutionOutput>(`${root}/output`)
      if (!active || active()) setFinalOutput(output.output)
    }
  }, [root])

  useEffect(() => {
    let active = true
    async function load() {
      try {
        const [workspaceResult, result, eventResults] = await Promise.all([
          apiRequest<Workspace>(`/workspaces/${workspaceId}`),
          apiRequest<ExecutionDetail>(root),
          apiRequest<ExecutionEvent[]>(`${root}/events`),
        ])
        if (!active) return
        setWorkspace(workspaceResult)
        statusRef.current = result.status
        setExecution(result)
        setNodes(result.nodes ?? [])
        setEvents(eventResults)
        if (isTerminalExecutionStatus(result.status)) {
          const output = await apiRequest<ExecutionOutput>(`${root}/output`)
          if (active) setFinalOutput(output.output)
        }
      } catch (cause) {
        if (active) setError(cause instanceof Error ? cause.message : 'Could not load execution')
      } finally {
        if (active) setLoading(false)
      }
    }
    void load()
    return () => { active = false }
  }, [root, workspaceId])

  const versionNumber = execution?.version_number
  useEffect(() => {
    if (versionNumber === undefined) return
    let active = true
    apiRequest<WorkflowVersion>(
      `/workspaces/${workspaceId}/workflows/${workflowId}/versions/${versionNumber}`,
    )
      .then((version) => {
        if (active) {
          setGraphNodes(version.nodes)
          setGraphEdges(version.edges)
        }
      })
      .catch((cause: unknown) => {
        if (active) setGraphError(cause instanceof Error ? cause.message : 'Could not load published workflow graph')
      })
    return () => { active = false }
  }, [versionNumber, workflowId, workspaceId])

  useEffect(() => {
    if (!execution || isTerminalExecutionStatus(execution.status)) return
    const timer = window.setInterval(() => {
      if (!isTerminalExecutionStatus(statusRef.current ?? 'pending')) {
        void refresh().catch((cause: unknown) => {
          setError(cause instanceof Error ? cause.message : 'Could not refresh execution')
        })
      }
    }, 3000)
    return () => window.clearInterval(timer)
  }, [execution, refresh])

  async function cancelExecution() {
    setCancelling(true)
    setCancelError('')
    try {
      const updated = await apiRequest<ExecutionSummary>(`${root}/cancel`, { method: 'POST' })
      statusRef.current = updated.status
      setExecution((previous) => previous ? { ...previous, ...updated } : updated)
    } catch (cause) {
      setCancelError(cause instanceof Error ? cause.message : 'Could not cancel execution')
    } finally {
      setCancelling(false)
    }
  }

  const nodeExecutionByKey = new Map(nodes.map((node) => [node.node_key, node]))
  const flowNodes: ExecutionFlowNode[] = graphNodes.map((graphNode) => {
    const executionNode = nodeExecutionByKey.get(graphNode.id)
    return {
      id: graphNode.id,
      type: 'executionNode',
      position: graphNode.position,
      data: {
        label: graphNode.label || graphNode.type.replaceAll('_', ' '),
        status: executionNode?.status ?? 'pending',
        output: executionNode?.output,
        error: executionNode?.error_message ?? null,
      },
    }
  })
  const flowEdges = graphEdges.map((edge) => ({
    id: edge.id,
    source: edge.source,
    target: edge.target,
    sourceHandle: edge.sourceHandle ?? undefined,
    targetHandle: edge.targetHandle ?? undefined,
    label: edge.label ?? undefined,
  }))

  if (loading) return <p className="centered-status" role="status">Loading execution…</p>
  return (
    <main className="page-shell">
      <header className="topbar">
        <Link className="brand" to="/workspaces"><span>F</span> FlowForge</Link>
        <nav>
          <Link to={`/workspaces/${workspaceId}/workflows/${workflowId}/executions`}>Executions</Link>
          <Link to={`/workspaces/${workspaceId}/workflows`}>Workflows</Link>
        </nav>
      </header>
      <section className="page-content execution-details">
        <p className="eyebrow">EXECUTION / v{execution?.version_number}</p>
        <div className="workflow-heading">
          <div>
            <h1>{execution?.workflow_name ?? 'Execution details'}</h1>
            {execution && <span className={`status-pill status-${execution.status}`}>{execution.status}</span>}
          </div>
          {execution && canCancel && !isTerminalExecutionStatus(execution.status) && (
            <button className="danger-button" disabled={cancelling || execution.cancellation_requested}
              onClick={() => void cancelExecution()}>
              {execution.cancellation_requested ? 'Cancellation requested' : cancelling ? 'Cancelling…' : 'Cancel execution'}
            </button>
          )}
        </div>
        {error && <p className="error-banner" role="alert">{error}</p>}
        {cancelError && <p className="error-banner" role="alert">{cancelError}</p>}
        <div className="execution-summary panel">
          <div><small>Execution ID</small><code>{execution?.id}</code></div>
          <div><small>Trigger</small><strong>{execution?.trigger_type}</strong></div>
          <div><small>Created</small><strong>{execution ? new Date(execution.created_at).toLocaleString() : '—'}</strong></div>
          <div><small>Duration</small><strong>{execution?.duration_ms === null || execution?.duration_ms === undefined ? '—' : `${execution.duration_ms} ms`}</strong></div>
        </div>
        {execution?.error_message && <p className="error-banner" role="alert">
          {execution.error_category && <strong>{execution.error_category}: </strong>}{execution.error_message}
        </p>}
        <section className="panel execution-graph-panel">
          <h2>Workflow graph</h2>
          {graphError && <p className="error-banner" role="alert">{graphError}</p>}
          {!graphError && !graphNodes.length && <p className="muted">No graph nodes are available for this published version.</p>}
          {graphNodes.length > 0 && (
            <div className="execution-graph">
              <ReactFlow nodes={flowNodes} edges={flowEdges} nodeTypes={{ executionNode: ExecutionNodeView }}
                nodesDraggable={false} nodesConnectable={false} elementsSelectable fitView>
                <Background /><Controls />
              </ReactFlow>
            </div>
          )}
        </section>
        <section className="panel execution-nodes">
          <h2>Node executions</h2>
          {!nodes.length ? <p className="muted">No node execution data yet.</p> : nodes.map((node) => (
            <article key={node.id} className="execution-node-row">
              <div className="execution-node-heading">
                <div><strong>{node.node_key}</strong><small>{node.node_type} · attempt {node.attempt_number}</small></div>
                <span className={`status-pill status-${node.status}`}>{node.status}</span>
              </div>
              {node.error_message && <p className="execution-node-error" role="alert">
                {node.error_category && <strong>{node.error_category}: </strong>}{node.error_message}
              </p>}
              <div className="execution-node-values">
                <div><h3>Input</h3><pre>{pretty(node.input)}</pre></div>
                <div><h3>Output</h3><pre>{pretty(node.output)}</pre></div>
              </div>
            </article>
          ))}
        </section>
        <section className="panel execution-events">
          <h2>Execution events</h2>
          {!events.length ? <p className="muted">No events recorded yet.</p> : (
            <ol>{events.map((event) => (
              <li key={event.id}>
                <time>{new Date(event.occurred_at).toLocaleString()}</time>
                <strong>{event.event_type}</strong>
                {event.node_key && <span>{event.node_key}</span>}
                {event.status && <span className={`status-pill status-${event.status}`}>{event.status}</span>}
                <p>{event.message}</p>
                {!!Object.keys(event.metadata ?? {}).length && <pre>{pretty(event.metadata)}</pre>}
              </li>
            ))}</ol>
          )}
        </section>
        <section className="panel execution-output">
          <h2>Execution input and output</h2>
          <div className="execution-node-values">
            <div><h3>Input</h3><pre>{pretty(execution?.input)}</pre></div>
            <div><h3>Output</h3><pre>{pretty(finalOutput !== undefined ? finalOutput : execution?.output)}</pre></div>
          </div>
        </section>
      </section>
    </main>
  )
}
