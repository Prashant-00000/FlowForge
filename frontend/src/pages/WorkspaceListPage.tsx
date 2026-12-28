import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { apiRequest, ApiError } from '../api/client'
import { useAuth } from '../auth/auth-context'

type Workspace = { id: string; name: string; slug: string; role: string; created_at: string }

export function WorkspaceListPage() {
  const { user, logout } = useAuth()
  const navigate = useNavigate()
  const [workspaces, setWorkspaces] = useState<Workspace[]>([])
  const [name, setName] = useState('')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    let active = true
    apiRequest<Workspace[]>('/workspaces')
      .then((items) => {
        if (active) setWorkspaces(items)
      })
      .catch((cause: unknown) => {
        if (active) {
          setError(cause instanceof Error ? cause.message : 'Could not load workspaces')
        }
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => { active = false }
  }, [])

  async function createWorkspace(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      const workspace = await apiRequest<Workspace>('/workspaces', {
        method: 'POST',
        body: JSON.stringify({ name }),
      })
      setWorkspaces((items) => [...items, workspace])
      setName('')
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not create workspace')
    } finally {
      setBusy(false)
    }
  }

  async function signOut() {
    try {
      await logout()
      navigate('/login')
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Could not sign out')
    }
  }

  return (
    <main className="page-shell">
      <header className="topbar">
        <Link className="brand" to="/workspaces"><span>F</span> FlowForge</Link>
        <nav><Link to="/profile">{user?.full_name}</Link><button className="quiet-button" onClick={signOut}>Sign out</button></nav>
      </header>
      <section className="page-content">
        <p className="eyebrow">YOUR ORGANIZATION</p>
        <h1>Your workspaces</h1>
        <p className="muted">Select a workspace or create one to start collaborating.</p>
        {error && <p className="error-banner" role="alert">{error}</p>}
        {loading ? <p role="status">Loading workspaces…</p> : (
          <div className="workspace-grid">
            {workspaces.map((workspace) => (
              <article className="workspace-card" key={workspace.id}>
                <div className="workspace-icon">{workspace.name.slice(0, 1).toUpperCase()}</div>
                <h2>{workspace.name}</h2>
                <p>{workspace.role}</p>
                <Link className="primary-button link-button" to={`/workspaces/${workspace.id}/team`}>Open workspace</Link>
                <Link className="workspace-workflows-link" to={`/workspaces/${workspace.id}/workflows`}>Manage workflows</Link>
              </article>
            ))}
            {!workspaces.length && <p className="empty-state">No workspaces yet. Create one to get started.</p>}
          </div>
        )}
        <form className="create-workspace" onSubmit={createWorkspace}>
          <h2>Create a workspace</h2>
          <label>Workspace name<input required maxLength={120} value={name} onChange={(event) => setName(event.target.value)} placeholder="e.g. Operations" /></label>
          <button className="primary-button" disabled={busy}>{busy ? 'Creating…' : 'Create workspace'}</button>
        </form>
      </section>
    </main>
  )
}
