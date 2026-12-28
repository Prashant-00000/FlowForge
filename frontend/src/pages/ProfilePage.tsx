import { useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { apiRequest, setSessionFromResponse } from '../api/client'
import type { AuthResponse } from '../api/client'
import { useAuth } from '../auth/auth-context'

export function ProfilePage() {
  const { user, logout, updateProfile } = useAuth()
  const navigate = useNavigate()
  const [fullName, setFullName] = useState(user?.full_name ?? '')
  const [currentPassword, setCurrentPassword] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [logoutError, setLogoutError] = useState('')
  const [profileBusy, setProfileBusy] = useState(false)
  const [passwordBusy, setPasswordBusy] = useState(false)

  async function saveProfile(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setMessage('')
    setError('')
    setProfileBusy(true)
    try {
      await updateProfile(fullName)
      setMessage('Profile updated.')
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not update profile')
    } finally {
      setProfileBusy(false)
    }
  }

  async function changePassword(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setMessage('')
    setError('')
    setPasswordBusy(true)
    try {
      const result = await apiRequest<AuthResponse>('/auth/change-password', {
        method: 'POST',
        body: JSON.stringify({
          current_password: currentPassword,
          new_password: newPassword,
        }),
      })
      setSessionFromResponse(result)
      setCurrentPassword('')
      setNewPassword('')
      setMessage('Password updated. Other sessions were revoked.')
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not change password')
    } finally {
      setPasswordBusy(false)
    }
  }

  async function signOut() {
    try {
      await logout()
      navigate('/login')
    } catch (cause) {
      setLogoutError(cause instanceof Error ? cause.message : 'Could not sign out')
    }
  }

  return (
    <main className="page-shell">
      <header className="topbar"><Link className="brand" to="/workspaces"><span>F</span> FlowForge</Link><nav><Link to="/workspaces">Workspaces</Link><button className="quiet-button" onClick={() => void signOut()}>Sign out</button></nav></header>
      <section className="page-content narrow-content">
        <p className="eyebrow">ACCOUNT</p><h1>Your profile</h1>
        {logoutError && <p className="error-banner" role="alert">{logoutError}</p>}
        {error && <p className="error-banner" role="alert">{error}</p>}
        {message && <p className="success-message" role="status">{message}</p>}
        <form className="panel password-form" onSubmit={saveProfile}>
          <h2>Profile details</h2>
          <label>Full name<input required minLength={1} maxLength={120} autoComplete="name" value={fullName} onChange={(event) => setFullName(event.target.value)} /></label>
          <label>Email address<input type="email" value={user?.email ?? ''} readOnly /></label>
          <button className="primary-button" disabled={profileBusy}>{profileBusy ? 'Saving…' : 'Save profile'}</button>
        </form>
        <form className="panel password-form" onSubmit={changePassword}>
          <h2>Change password</h2>
          <label>Current password<input required type="password" autoComplete="current-password" value={currentPassword} onChange={(event) => setCurrentPassword(event.target.value)} /></label>
          <label>New password<input required type="password" minLength={12} maxLength={256} autoComplete="new-password" value={newPassword} onChange={(event) => setNewPassword(event.target.value)} /></label>
          <button className="primary-button" disabled={passwordBusy}>{passwordBusy ? 'Updating…' : 'Update password'}</button>
        </form>
      </section>
    </main>
  )
}
