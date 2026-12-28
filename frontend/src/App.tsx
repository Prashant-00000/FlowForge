import { lazy, Suspense } from 'react'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { AuthProvider } from './auth/AuthProvider'
import { useAuth } from './auth/auth-context'
import { ProtectedRoute } from './auth/ProtectedRoute'
import { InvitationAcceptPage } from './pages/InvitationAcceptPage'
import { LoginPage } from './pages/LoginPage'
import { ProfilePage } from './pages/ProfilePage'
import { RegisterPage } from './pages/RegisterPage'
import { TeamPage } from './pages/TeamPage'
import { WorkspaceListPage } from './pages/WorkspaceListPage'
import { WorkflowDashboardPage } from './pages/WorkflowDashboardPage'
import { WorkflowHistoryPage } from './pages/WorkflowHistoryPage'
import { ExecutionDashboardPage } from './pages/ExecutionDashboardPage'
import { ExecutionDetailsPage } from './pages/ExecutionDetailsPage'
import './App.css'

const WorkflowEditorPage = lazy(() => import('./pages/WorkflowEditorPage').then(
  (module) => ({ default: module.WorkflowEditorPage }),
))

function HomeRedirect() {
  const { user, loading } = useAuth()
  if (loading) return <p className="centered-status" role="status">Restoring session…</p>
  return <Navigate to={user ? '/workspaces' : '/login'} replace />
}

function AppRoutes() {
  return (
    <Routes>
      <Route path="/" element={<HomeRedirect />} />
      <Route path="/login" element={<LoginPage />} />
      <Route path="/register" element={<RegisterPage />} />
      <Route path="/workspaces" element={<ProtectedRoute><WorkspaceListPage /></ProtectedRoute>} />
      <Route path="/workspaces/:workspaceId/team" element={<ProtectedRoute><TeamPage /></ProtectedRoute>} />
      <Route path="/workspaces/:workspaceId/workflows" element={<ProtectedRoute><WorkflowDashboardPage /></ProtectedRoute>} />
      <Route path="/workspaces/:workspaceId/workflows/:workflowId/versions" element={<ProtectedRoute><WorkflowHistoryPage /></ProtectedRoute>} />
      <Route path="/workspaces/:workspaceId/workflows/:workflowId/executions" element={<ProtectedRoute><ExecutionDashboardPage /></ProtectedRoute>} />
      <Route path="/workspaces/:workspaceId/workflows/:workflowId/executions/:executionId" element={<ProtectedRoute><ExecutionDetailsPage /></ProtectedRoute>} />
      <Route path="/workspaces/:workspaceId/workflows/:workflowId/versions/:versionNumber" element={
        <ProtectedRoute><Suspense fallback={<p className="centered-status" role="status">Loading workflow editor…</p>}><WorkflowEditorPage /></Suspense></ProtectedRoute>
      } />
      <Route path="/workspaces/:workspaceId/workflows/:workflowId" element={
        <ProtectedRoute><Suspense fallback={<p className="centered-status" role="status">Loading workflow editor…</p>}><WorkflowEditorPage /></Suspense></ProtectedRoute>
      } />
      <Route path="/invitations/accept" element={<ProtectedRoute><InvitationAcceptPage /></ProtectedRoute>} />
      <Route path="/profile" element={<ProtectedRoute><ProfilePage /></ProtectedRoute>} />
      <Route path="*" element={<HomeRedirect />} />
    </Routes>
  )
}

function App() {
  return <BrowserRouter><AuthProvider><AppRoutes /></AuthProvider></BrowserRouter>
}

export default App
