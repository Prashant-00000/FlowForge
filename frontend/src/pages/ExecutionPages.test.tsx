import { cleanup, render, screen, act } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ExecutionDashboardPage } from './ExecutionDashboardPage'
import { ExecutionDetailsPage, ExecutionNodeCard } from './ExecutionDetailsPage'

const mocks = vi.hoisted(() => ({ apiRequest: vi.fn(), role: 'operator' }))
vi.mock('../api/client', () => ({ apiRequest: mocks.apiRequest }))
vi.mock('@xyflow/react', () => ({
  Background: () => null,
  Controls: () => null,
  ReactFlow: () => <div data-testid="execution-graph" />,
}))

const execution = {
  id: 'execution-1',
  workspace_id: 'workspace-1',
  workflow_id: 'workflow-1',
  workflow_name: 'Daily report',
  workflow_version_id: 'version-1',
  version_number: 2,
  status: 'running',
  trigger_type: 'manual',
  input: { count: 2 },
  output: null,
  error_category: null,
  error_message: null,
  created_at: '2026-03-01T10:00:00Z',
  started_at: '2026-03-01T10:00:01Z',
  completed_at: null,
  duration_ms: null,
  cancellation_requested: false,
  nodes: [{
    id: 'node-exec-1',
    execution_id: 'execution-1',
    node_key: 'fetch',
    node_type: 'http_request',
    status: 'failed',
    attempt_number: 1,
    input: { url: 'https://example.test' },
    output: null,
    error_category: 'http_error',
    error_message: 'Upstream unavailable',
    started_at: null,
    completed_at: null,
    duration_ms: null,
  }],
}

function renderDashboard() {
  return render(
    <MemoryRouter initialEntries={['/workspaces/workspace-1/workflows/workflow-1/executions']}>
      <Routes><Route path="/workspaces/:workspaceId/workflows/:workflowId/executions"
        element={<ExecutionDashboardPage />} /></Routes>
    </MemoryRouter>,
  )
}

function renderDetails() {
  return render(
    <MemoryRouter initialEntries={['/workspaces/workspace-1/workflows/workflow-1/executions/execution-1']}>
      <Routes><Route path="/workspaces/:workspaceId/workflows/:workflowId/executions/:executionId"
        element={<ExecutionDetailsPage />} /></Routes>
    </MemoryRouter>,
  )
}

describe('execution pages', () => {
  beforeEach(() => {
    mocks.apiRequest.mockReset()
    mocks.apiRequest.mockImplementation(async (path: string) => {
      if (path === '/workspaces/workspace-1') return { name: 'Team', role: mocks.role }
      if (path === '/workspaces/workspace-1/workflows/workflow-1') {
        return { id: 'workflow-1', workspace_id: 'workspace-1', name: 'Daily report' }
      }
      if (path.includes('/executions?')) return { items: [execution], total: 1, limit: 10, offset: 0 }
      if (path.endsWith('/events')) return []
      if (path.endsWith('/output')) return { output: { ok: true }, status: 'succeeded' }
      if (path.endsWith('/executions/execution-1')) return execution
      if (path.endsWith('/versions/2')) return {
        nodes: [{ id: 'fetch', type: 'http_request', label: 'Fetch data', position: { x: 0, y: 0 } }],
        edges: [],
      }
      if (path.endsWith('/cancel')) return { ...execution, status: 'cancelled' }
      throw new Error(`Unexpected API request: ${path}`)
    })
  })
  afterEach(() => {
    vi.useRealTimers()
    cleanup()
  })

  it('renders execution status in the workflow execution dashboard', async () => {
    renderDashboard()
    expect(await screen.findByText('running')).toBeInTheDocument()
    expect(screen.getByText('Daily report')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Execution execution-1' })).toBeInTheDocument()
  })

  it('shows execution node status, output and node error', async () => {
    renderDetails()
    expect(await screen.findByText('Upstream unavailable')).toBeInTheDocument()
    expect(screen.getAllByText('failed').length).toBeGreaterThan(0)
    expect(screen.getByText('http_error:')).toBeInTheDocument()
    expect(screen.getByText(/https:\/\/example\.test/)).toBeInTheDocument()
    expect(await screen.findByTestId('execution-graph')).toBeInTheDocument()
  })

  it('exposes cancellation only to permitted roles', async () => {
    mocks.role = 'viewer'
    renderDetails()
    await screen.findByText('Daily report')
    expect(screen.queryByRole('button', { name: 'Cancel execution' })).not.toBeInTheDocument()
    cleanup()
    mocks.role = 'operator'
    renderDetails()
    expect(await screen.findByRole('button', { name: 'Cancel execution' })).toBeInTheDocument()
  })

  it('polls execution details and events while the execution is nonterminal', async () => {
    vi.useFakeTimers()
    renderDetails()
    await act(async () => {
      await Promise.resolve()
      await Promise.resolve()
      await Promise.resolve()
    })
    const before = mocks.apiRequest.mock.calls.filter(([path]) => path.endsWith('/executions/execution-1')).length
    await act(async () => {
      await vi.advanceTimersByTimeAsync(3000)
    })
    const after = mocks.apiRequest.mock.calls.filter(([path]) => path.endsWith('/executions/execution-1')).length
    expect(after).toBeGreaterThan(before)
    expect(mocks.apiRequest.mock.calls.some(([path]) => path.endsWith('/events'))).toBe(true)
  })
})

describe('ExecutionNodeCard', () => {
  it('renders per-node status and error details', () => {
    render(<ExecutionNodeCard data={{
      label: 'Fetch data',
      status: 'failed',
      output: null,
      error: 'Request timed out',
    }} />)
    expect(screen.getByText('failed')).toBeInTheDocument()
    expect(screen.getByRole('alert')).toHaveTextContent('Request timed out')
  })
})
