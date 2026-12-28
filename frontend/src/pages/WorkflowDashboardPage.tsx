import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { apiRequest } from '../api/client'
import { useAuth } from '../auth/auth-context'
import type { WorkflowPage, WorkflowSummary } from '../workflows/types'

type Workspace = { id: string; name: string; role: string }

export function WorkflowDashboardPage() {
  const { workspaceId = '' } = useParams()
  const { user } = useAuth()
  const navigate = useNavigate()
  const [workspace, setWorkspace] = useState<Workspace | null>(null)
  const [page, setPage] = useState<WorkflowPage | null>(null)
  const [search, setSearch] = useState('')
  const [statusFilter, setStatusFilter] = useState('')
  const [offset, setOffset] = useState(0)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const pageSize = 10
  const base = `/workspaces/${workspaceId}/workflows`
  const canCreate = ['owner', 'administrator', 'editor'].includes(workspace?.role ?? '')
  const canArchive = ['owner', 'administrator'].includes(workspace?.role ?? '')

  useEffect(() => {
    let active = true
    const query = new URLSearchParams({ limit: String(pageSize), offset: String(offset) })
    if (search.trim()) query.set('search', search.trim())
    if (statusFilter) query.set('status', statusFilter)
    Promise.all([
      apiRequest<Workspace>(`/workspaces/${workspaceId}`),
      apiRequest<WorkflowPage>(`${base}?${query.toString()}`),
    ])
      .then(([workspaceResult, workflowResult]) => {
        if (active) {
          setWorkspace(workspaceResult)
          setPage(workflowResult)
        }
      })
      .catch((cause: unknown) => {
        if (active) setError(cause instanceof Error ? cause.message : 'Could not load workflows')
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => { active = false }
  }, [base, offset, search, statusFilter, workspaceId])

  async function createWorkflow() {
    setBusy(true)
    setError('')
    try {
      const workflow = await apiRequest<WorkflowSummary>(base, {
        method: 'POST',
        body: JSON.stringify({ name: 'Untitled workflow', description: '' }),
      })
      navigate(`${base}/${workflow.id}`)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not create workflow')
    } finally {
      setBusy(false)
    }
  }

  async function duplicateWorkflow(workflow: WorkflowSummary) {
    setBusy(true)
    setError('')
    try {
      const copy = await apiRequest<WorkflowSummary>(`${base}/${workflow.id}/duplicate`, {
        method: 'POST',
        body: JSON.stringify({}),
      })
      navigate(`${base}/${copy.id}`)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not duplicate workflow')
    } finally {
      setBusy(false)
    }
  }

  async function archiveWorkflow(workflow: WorkflowSummary) {
    if (!window.confirm(`Archive "${workflow.name}"?`)) return
    setBusy(true)
    setError('')
    try {
      await apiRequest<void>(`${base}/${workflow.id}`, { method: 'DELETE' })
      setPage((previous) => previous ? {
        ...previous,
        items: previous.items.filter((item) => item.id !== workflow.id),
        total: previous.total - 1,
      } : previous)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not archive workflow')
    } finally {
      setBusy(false)
    }
  }

  return (
    <main className="page-shell">
      <header className="topbar">
        <Link className="brand" to="/workspaces"><span>F</span> FlowForge</Link>
        <nav>
          <Link to={`/workspaces/${workspaceId}/team`}>Team</Link>
          <Link to="/profile">{user?.full_name}</Link>
          <Link to="/workspaces">Workspaces</Link>
        </nav>
      </header>
      <section className="page-content workflow-dashboard">
        <div className="workflow-heading">
          <div>
            <p className="eyebrow">{workspace?.name ?? 'WORKSPACE'} / AUTOMATION</p>
            <h1>Workflows</h1>
            <p className="muted">Design, validate and publish versioned workflow definitions.</p>
          </div>
          {canCreate && <button className="primary-button" disabled={busy} onClick={() => void createWorkflow()}>
            {busy ? 'Creating…' : 'Create workflow'}
          </button>}
        </div>
        {error && <p className="error-banner" role="alert">{error}</p>}
        <div className="workflow-filters panel">
          <label>Search workflows
            <input aria-label="Search workflows" value={search} onChange={(event) => {
              setSearch(event.target.value)
              setOffset(0)
              setLoading(true)
              setError('')
            }} placeholder="Name contains…" />
          </label>
          <label>Status
            <select aria-label="Workflow status filter" value={statusFilter} onChange={(event) => {
              setStatusFilter(event.target.value)
              setOffset(0)
              setLoading(true)
              setError('')
            }}>
              <option value="">Active workflows</option>
              <option value="draft">Draft</option>
              <option value="published">Published</option>
              <option value="archived">Archived</option>
            </select>
          </label>
          <span className="muted">{page?.total ?? 0} workflows</span>
        </div>
        {loading ? <p role="status">Loading workflows…</p> : (
          <>
            <div className="workflow-table-wrap">
              <table className="workflow-table">
                <thead><tr>
                  <th>Name</th><th>Status</th><th>Latest version</th><th>Creator</th><th>Last updated</th><th>Actions</th>
                </tr></thead>
                <tbody>
                  {page?.items.map((workflow) => (
                    <tr key={workflow.id}>
                      <td><Link className="workflow-name" to={`${base}/${workflow.id}`}>{workflow.name}</Link>
                        <small>{workflow.description || 'No description'}</small></td>
                      <td><span className={`status-pill status-${workflow.status}`}>{workflow.status}</span></td>
                      <td>{workflow.latest_version_number ? `v${workflow.latest_version_number}` : '—'}</td>
                      <td>{workflow.creator_name ?? 'Former member'}</td>
                      <td>{new Date(workflow.updated_at).toLocaleString()}</td>
                      <td className="workflow-actions">
                        {workflow.status !== 'archived' && <Link to={`${base}/${workflow.id}`}>Edit</Link>}
                        {workflow.latest_version_number && <Link to={`${base}/${workflow.id}/versions`}>History</Link>}
                        <Link to={`${base}/${workflow.id}/executions`}>Executions</Link>
                        {canCreate && workflow.status !== 'archived' && <button disabled={busy} onClick={() => void duplicateWorkflow(workflow)}>Duplicate</button>}
                        {canArchive && workflow.status !== 'archived' && <button className="danger-text" disabled={busy} onClick={() => void archiveWorkflow(workflow)}>Archive</button>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {!page?.items.length && <div className="empty-state panel">No workflows match these filters.</div>}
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
