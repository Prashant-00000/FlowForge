import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { apiRequest } from '../api/client'

type AcceptedMember = { member_id: string; role: string }

export function InvitationAcceptPage() {
  const navigate = useNavigate()
  const [token, setToken] = useState(
    () => new URLSearchParams(window.location.hash.slice(1)).get('token') ?? '',
  )
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (window.location.hash) {
      window.history.replaceState(null, '', `${window.location.pathname}${window.location.search}`)
    }
  }, [])

  async function accept(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')
    setBusy(true)
    try {
      const result = await apiRequest<AcceptedMember>('/invitations/accept', {
        method: 'POST',
        body: JSON.stringify({ token }),
      })
      setToken('')
      window.history.replaceState(null, '', `${window.location.pathname}${window.location.search}`)
      navigate('/workspaces', { replace: true, state: { acceptedRole: result.role } })
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Invitation could not be accepted')
    } finally {
      setBusy(false)
    }
  }

  return (
    <main className="page-shell">
      <header className="topbar"><Link className="brand" to="/workspaces"><span>F</span> FlowForge</Link><nav><Link to="/workspaces">Workspaces</Link></nav></header>
      <section className="page-content narrow-content">
        <p className="eyebrow">WORKSPACE ACCESS</p><h1>Accept an invitation</h1>
        <p className="muted">Sign in with the email address that received the invitation. The single-use token is read from the invitation link fragment and is not sent in browser requests.</p>
        <form className="panel password-form" onSubmit={accept}>
          {error && <p className="error-banner" role="alert">{error}</p>}
          <label>Invitation token<input required minLength={32} maxLength={256} value={token} onChange={(event) => setToken(event.target.value)} /></label>
          <button className="primary-button" disabled={busy}>{busy ? 'Accepting…' : 'Accept invitation'}</button>
        </form>
      </section>
    </main>
  )
}
