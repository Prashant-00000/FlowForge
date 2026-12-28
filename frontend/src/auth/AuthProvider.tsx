import { useEffect, useMemo, useState } from 'react'
import { apiRequest, ApiError, refreshSession, setAccessToken, setSessionFromResponse } from '../api/client'
import type { AuthResponse, User } from '../api/client'
import { AuthContext } from './auth-context'
import type { Credentials, Registration } from './auth-context'

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let active = true
    refreshSession()
      .then((result) => {
        if (active) setUser(result?.user ?? null)
      })
      .catch((cause: unknown) => {
        if (active) {
          setError(cause instanceof Error ? cause.message : 'Could not restore session')
        }
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => {
      active = false
    }
  }, [])

  async function establishSession(path: string, payload: object) {
    setError(null)
    const result = await apiRequest<AuthResponse>(
      path,
      { method: 'POST', body: JSON.stringify(payload) },
      false,
    )
    setSessionFromResponse(result)
    setUser(result.user)
  }

  async function login(credentials: Credentials) {
    await establishSession('/auth/login', credentials)
  }

  async function register(payload: Registration) {
    await establishSession('/auth/register', payload)
  }

  async function updateProfile(fullName: string) {
    setError(null)
    const updatedUser = await apiRequest<User>('/auth/me', {
      method: 'PATCH',
      body: JSON.stringify({ full_name: fullName }),
    })
    setUser(updatedUser)
  }

  async function logout() {
    try {
      await apiRequest<void>('/auth/logout', { method: 'POST' }, false)
    } catch (cause) {
      if (!(cause instanceof ApiError && cause.status === 401)) throw cause
    } finally {
      setAccessToken(null)
      setUser(null)
    }
  }

  const value = useMemo(
    () => ({ user, loading, error, login, register, updateProfile, logout }),
    [user, loading, error],
  )
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}
