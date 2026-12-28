import { useCallback, useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { apiRequest, ApiError } from '../api/client'
import { useAuth } from '../auth/auth-context'

type Workspace = { id: string; name: string; role: string }
type Member = { member_id: string; user_id: string; email: string; full_name: string; role: string }
type Invitation = { email: string; expires_at: string; delivery_status: 'sent' }
const roleOptions = ['administrator', 'editor', 'operator', 'viewer']

async function fetchTeam(workspaceId: string): Promise<{ workspace: Workspace; members: Member[] }> {
  const workspace = await apiRequest<Workspace>(`/workspaces/${workspaceId}`)
  const members = ['owner', 'administrator', 'viewer'].includes(workspace.role)
    ? await apiRequest<Member[]>(`/workspaces/${workspaceId}/members`)
    : []
  return { workspace, members }
}

export function TeamPage() {
  const { workspaceId = '' } = useParams()
  const { user } = useAuth()
  const navigate = useNavigate()
  const [workspace, setWorkspace] = useState<Workspace | null>(null)
  const [members, setMembers] = useState<Member[]>([])
  const [email, setEmail] = useState('')
  const [inviteRole, setInviteRole] = useState('viewer')
  const [invitation, setInvitation] = useState<Invitation | null>(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [busyMemberId, setBusyMemberId] = useState<string | null>(null)

  const reload = useCallback(async () => {
    const result = await fetchTeam(workspaceId)
    setWorkspace(result.workspace)
    setMembers(result.members)
  }, [workspaceId])

  useEffect(() => {
    let active = true
    fetchTeam(workspaceId)
      .then((result) => {
        if (active) {
          setWorkspace(result.workspace)
          setMembers(result.members)
        }
      })
      .catch((cause: unknown) => {
        if (active) {
          setError(cause instanceof Error ? cause.message : 'Could not load workspace team')
        }
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => { active = false }
  }, [workspaceId])

  async function invite(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      const result = await apiRequest<Invitation>(`/workspaces/${workspaceId}/invitations`, {
        method: 'POST',
        body: JSON.stringify({ email, role: inviteRole }),
      })
      setInvitation(result)
      setEmail('')
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not invite member')
    } finally {
      setBusy(false)
    }
  }

  async function changeRole(member: Member, role: string) {
    setError('')
    setBusyMemberId(member.member_id)
    try {
      await apiRequest<Member>(`/workspaces/${workspaceId}/members/${member.member_id}`, {
        method: 'PATCH',
        body: JSON.stringify({ role }),
      })
      await reload()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not update role')
    } finally {
      setBusyMemberId(null)
    }
  }

  async function removeMember(member: Member) {
    if (!window.confirm(`Remove ${member.email} from this workspace?`)) return
    setError('')
    setBusyMemberId(member.member_id)
    try {
      await apiRequest<void>(`/workspaces/${workspaceId}/members/${member.member_id}`, { method: 'DELETE' })
      await reload()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not remove member')
    } finally {
      setBusyMemberId(null)
    }
  }

  async function archiveWorkspace() {
    if (!workspace || !window.confirm(`Archive ${workspace.name}?`)) return
    try {
      await apiRequest<void>(`/workspaces/${workspaceId}`, { method: 'DELETE' })
      navigate('/workspaces')
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Could not archive workspace')
    }
  }

  if (loading) return <main className="page-shell"><p role="status">Loading team…</p></main>
  const canManage = workspace?.role === 'owner' || workspace?.role === 'administrator'
  const canGrantAdmin = workspace?.role === 'owner'
  const canReadMembers = ['owner', 'administrator', 'viewer'].includes(workspace?.role ?? '')
  return (
    <main className="page-shell">
      <header className="topbar">
        <Link className="brand" to="/workspaces"><span>F</span> FlowForge</Link>
        <nav><Link to="/profile">{user?.full_name}</Link><Link to="/workspaces">Workspaces</Link></nav>
      </header>
      <section className="page-content">
        <p className="eyebrow">WORKSPACE / TEAM</p>
        <h1>{workspace?.name ?? 'Workspace team'}</h1>
        <p className="muted">You have the <strong>{workspace?.role}</strong> role in this workspace.</p>
        {error && <p className="error-banner" role="alert">{error}</p>}
        {canReadMembers && <section className="panel">
          <div className="section-heading"><div><h2>Members</h2><p className="muted">Workspace access is enforced by the API.</p></div><span>{members.length} members</span></div>
          <div className="member-list">
            {members.map((member) => (
              <article className="member-row" key={member.member_id}>
                <div className="avatar">{member.full_name.slice(0, 1).toUpperCase()}</div>
                <div className="member-identity"><strong>{member.full_name}{member.user_id === user?.id ? ' (you)' : ''}</strong><small>{member.email}</small></div>
                {canManage && (
                  <select disabled={busyMemberId === member.member_id || (member.role === 'owner' && !canGrantAdmin)} aria-label={`Role for ${member.email}`} value={member.role} onChange={(event) => void changeRole(member, event.target.value)}>
                    {[...new Set([...roleOptions.filter((role) => canGrantAdmin || role !== 'administrator'), member.role])].map((role) => <option key={role} value={role}>{role}</option>)}
                  </select>
                )}
                {!canManage && <span className="role-label">{member.role}</span>}
                {canManage && member.role !== 'owner' && <button className="danger-button" disabled={busyMemberId === member.member_id} onClick={() => void removeMember(member)}>{busyMemberId === member.member_id ? 'Saving…' : 'Remove'}</button>}
              </article>
            ))}
          </div>
        </section>}
        {!canReadMembers && <p className="muted">Your workspace role does not include access to the member directory.</p>}
        {canManage && (
          <section className="panel">
            <h2>Invite a member</h2>
            <p className="muted">A single-use invitation link will be delivered to the invitee by email.</p>
            <form className="invite-form" onSubmit={invite}>
              <label>Email address<input required type="email" value={email} onChange={(event) => setEmail(event.target.value)} /></label>
              <label>Workspace role<select value={inviteRole} onChange={(event) => setInviteRole(event.target.value)}>{['editor', 'operator', 'viewer', ...(canGrantAdmin ? ['administrator'] : [])].map((role) => <option key={role} value={role}>{role}</option>)}</select></label>
              <button className="primary-button" disabled={busy}>{busy ? 'Creating…' : 'Create invitation'}</button>
            </form>
            {invitation && <div className="success-panel" role="status"><strong>Invitation email sent to {invitation.email}</strong><small>Expires {new Date(invitation.expires_at).toLocaleString()}</small></div>}
          </section>
        )}
        {workspace?.role === 'owner' && <button className="danger-button archive-button" onClick={() => void archiveWorkspace()}>Archive workspace</button>}
      </section>
    </main>
  )
}
