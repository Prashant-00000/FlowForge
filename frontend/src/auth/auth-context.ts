import { createContext, useContext } from 'react'
import type { User } from '../api/client'

export type Credentials = { email: string; password: string }
export type Registration = Credentials & { full_name: string }
export type AuthState = {
  user: User | null
  loading: boolean
  error: string | null
  login: (credentials: Credentials) => Promise<void>
  register: (payload: Registration) => Promise<void>
  updateProfile: (fullName: string) => Promise<void>
  logout: () => Promise<void>
}

export const AuthContext = createContext<AuthState | null>(null)

export function useAuth(): AuthState {
  const context = useContext(AuthContext)
  if (!context) throw new Error('useAuth must be used inside AuthProvider')
  return context
}
