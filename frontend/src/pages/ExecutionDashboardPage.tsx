import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { apiRequest } from '../api/client'
import type { ExecutionPage, ExecutionStatus } from '../executions/types'
import type { WorkflowSummary } from '../workflows/types'

const statuses: ExecutionStatus[] = ['pending', 'running', 'paused', 'succeeded', 'failed', 'cancelled']
const pageSize = 10

type Workspace = { name: string }

export function ExecutionDashboardPage() {
  const { workspaceId = '', workflowId = '' } = useParams()
  const root = `/workspaces/${workspaceId}/workflows/${workflowId}`
  const [workspace, setWorkspace] = useState<Workspace | null>(null)
  const [workflow, setWorkflow] = useState<WorkflowSummary | null>(null)
  const [page, setPage] = useState<ExecutionPage | null>(null)
  const [status, setStatus] = useState('')
  const [search, setSearch] = useState('')
  const [offset, setOffset] = useState(0)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  useEffect(() => {
    let active = true
    const query = new URLSearchParams({ limit: String(pageSize), offset: String(offset) })
    if (status) query.set('status', status)
    if (search.trim()) query.set('search', search.trim())
    Promise.all([
      apiRequest<Workspace>(`/workspaces/${workspaceId}`),
      apiRequest<WorkflowSummary>(root),
      apiRequest<ExecutionPage>(`${root}/executions?${query.toString()}`),
    ])
      .then(([workspaceResult, workflowResult, pageResult]) => {
        if (active) {
          setWorkspace(workspaceResult)
          setWorkflow(workflowResult)
          setPage(pageResult)
        }
      })
      .catch((cause: unknown) => {
        if (active) setError(cause instanceof Error ? cause.message : 'Could not load executions')
      })
      .finally(() => { if (active) setLoading(false) })
    return () => { active = false }
  }, [offset, root, search, status, workspaceId])

  return (
    <main className="page-shell">
      <header className="topbar">
        <Link className="brand" to="/workspaces"><span>F</span> FlowForge</Link>
        <nav>
          <Link to={`/workspaces/${workspaceId}/workflows`}>Workflows</Link>
          <Link to="/workspaces">Workspaces</Link>
        </nav>
      </header>
      <section className="page-content execution-dashboard">
        <p className="eyebrow">{workspace?.name ?? 'WORKSPACE'} / EXECUTIONS</p>
        <div className="workflow-heading">
          <div><h1>{workflow?.name ?? 'Workflow executions'}</h1>
            <p className="muted">Review execution status and inspect individual runs.</p></div>
          <Link className="quiet-link light-link" to={root}>Open workflow</Link>
        </div>
        {error && <p className="error-banner" role="alert">{error}</p>}
        <div className="workflow-filters panel">
          <label>Search executions
            <input aria-label="Search executions" value={search} onChange={(event) => {
              setSearch(event.target.value)
              setOffset(0)
              setLoading(true)
              setError('')
            }} />
          </label>
          <label>Status
            <select aria-label="Execution status filter" value={status} onChange={(event) => {
              setStatus(event.target.value)
              setOffset(0)
              setLoading(true)
              setError('')
            }}>
              <option value="">All statuses</option>
              {statuses.map((item) => <option key={item} value={item}>{item}</option>)}
            </select>
          </label>
          <span className="muted">{page?.total ?? 0} executions</span>
        </div>
        {loading ? <p role="status">Loading executions…</p> : (
          <>
            <div className="workflow-table-wrap">
              <table className="workflow-table">
                <thead><tr><th>Execution</th><th>Status</th><th>Version</th><th>Trigger</th><th>Started</th><th>Duration</th></tr></thead>
                <tbody>
                  {page?.items.map((execution) => (
                    <tr key={execution.id}>
                      <td><Link className="workflow-name" aria-label={`Execution ${execution.id}`}
                        to={`${root}/executions/${execution.id}`}>
                        {execution.id.slice(0, 8)}
                      </Link></td>
                      <td><span className={`status-pill status-${execution.status}`}>{execution.status}</span></td>
                      <td>v{execution.version_number}</td>
                      <td>{execution.trigger_type}</td>
                      <td>{execution.started_at ? new Date(execution.started_at).toLocaleString() : '—'}</td>
                      <td>{execution.duration_ms === null ? '—' : `${execution.duration_ms} ms`}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {!page?.items.length && <div className="empty-state panel">No executions found for this workflow.</div>}
            <div className="workflow-pagination">
              <button disabled={offset === 0 || loading} onClick={() => {
                setOffset(Math.max(0, offset - pageSize))
                setLoading(true)
              }}>Previous</button>
              <span>Showing {page?.items.length ?? 0} of {page?.total ?? 0}</span>
              <button disabled={loading || offset + pageSize >= (page?.total ?? 0)} onClick={() => {
                setOffset(offset + pageSize)
                setLoading(true)
              }}>Next</button>
            </div>
          </>
        )}
      </section>
    </main>
  )
}
