import { Navigate } from 'react-router-dom'
import { useAuth } from './auth-context'

export function ProtectedRoute({ children }: { children: React.ReactNode }) {
  const { user, loading } = useAuth()
  if (loading) return <p role="status">Restoring session…</p>
  if (!user) return <Navigate to="/login" replace />
  return children
}
