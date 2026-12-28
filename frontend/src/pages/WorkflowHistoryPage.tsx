import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { apiRequest } from '../api/client'
import type { WorkflowSummary, WorkflowVersion } from '../workflows/types'

type Workspace = { role: string }

export function WorkflowHistoryPage() {
  const { workspaceId = '', workflowId = '' } = useParams()
  const navigate = useNavigate()
  const [workspace, setWorkspace] = useState<Workspace | null>(null)
  const [workflow, setWorkflow] = useState<WorkflowSummary | null>(null)
  const [versions, setVersions] = useState<WorkflowVersion[]>([])
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const root = `/workspaces/${workspaceId}/workflows/${workflowId}`
  const canRestore = ['owner', 'administrator', 'editor'].includes(workspace?.role ?? '')
    && workflow?.status !== 'archived'

  useEffect(() => {
    let active = true
    Promise.all([
      apiRequest<Workspace>(`/workspaces/${workspaceId}`),
      apiRequest<WorkflowSummary>(root),
      apiRequest<WorkflowVersion[]>(`${root}/versions`),
    ])
      .then(([workspaceResult, workflowResult, versionResult]) => {
        if (active) {
          setWorkspace(workspaceResult)
          setWorkflow(workflowResult)
          setVersions(versionResult)
        }
      })
      .catch((cause: unknown) => {
        if (active) setError(cause instanceof Error ? cause.message : 'Could not load version history')
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => { active = false }
  }, [root, workspaceId])

  async function restoreVersion(versionNumber: number) {
    if (!workflow) return
    setBusy(true)
    setError('')
    try {
      await apiRequest(`${root}/versions/${versionNumber}/restore`, {
        method: 'POST',
        body: JSON.stringify({ expected_revision: workflow.workflow_revision }),
      })
      navigate(root)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not restore this version')
    } finally {
      setBusy(false)
    }
  }

  return (
    <main className="page-shell">
      <header className="topbar"><Link className="brand" to="/workspaces"><span>F</span> FlowForge</Link>
        <nav><Link to={`/workspaces/${workspaceId}/workflows`}>Workflows</Link><Link to="/workspaces">Workspaces</Link></nav>
      </header>
      <section className="page-content">
        <p className="eyebrow">VERSION HISTORY</p>
        <h1>{workflow?.name ?? 'Workflow versions'}</h1>
        <p className="muted">Published versions are immutable snapshots. Restoring one creates a new draft.</p>
        {error && <p role="alert" className="error-banner">{error}</p>}
        {loading ? <p role="status">Loading versions…</p> : versions.length ? (
          <div className="workflow-table-wrap panel">
            <table className="workflow-table">
              <thead><tr><th>Version</th><th>Published</th><th>Published by</th><th>Actions</th></tr></thead>
              <tbody>{versions.map((version) => (
                <tr key={version.id}>
                  <td>v{version.version_number}</td>
                  <td>{version.published_at ? new Date(version.published_at).toLocaleString() : '—'}</td>
                  <td>{version.published_by_name ?? 'Former member'}</td>
                  <td>
                    <Link to={`${root}/versions/${version.version_number}`}>View immutable version</Link>
                    {canRestore && <button className="history-restore" disabled={busy}
                      onClick={() => void restoreVersion(version.version_number)}>Restore as draft</button>}
                  </td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        ) : <div className="empty-state panel">No published versions yet.</div>}
      </section>
    </main>
  )
}
