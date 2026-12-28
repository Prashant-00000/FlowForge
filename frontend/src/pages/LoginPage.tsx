import { useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useAuth } from '../auth/auth-context'

export function LoginPage() {
  const { login, error: sessionError } = useAuth()
  const navigate = useNavigate()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')
    setBusy(true)
    try {
      await login({ email, password })
      navigate('/workspaces', { replace: true })
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Login failed')
    } finally {
      setBusy(false)
    }
  }

  return (
    <main className="auth-shell">
      <form className="auth-card" onSubmit={submit}>
        <div className="brand light-brand"><span>F</span> FlowForge</div>
        <p className="eyebrow">WORKSPACE AUTOMATION</p>
        <h1>Welcome back</h1>
        <p className="muted">Sign in to continue to your workspaces.</p>
        {(error || sessionError) && <p className="error-banner" role="alert">{error || sessionError}</p>}
        <label>Email address<input required type="email" autoComplete="email" value={email} onChange={(event) => setEmail(event.target.value)} /></label>
        <label>Password<input required type="password" autoComplete="current-password" value={password} onChange={(event) => setPassword(event.target.value)} /></label>
        <button className="primary-button" disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</button>
        <p className="auth-switch">New to FlowForge? <Link to="/register">Create an account</Link></p>
      </form>
    </main>
  )
}
