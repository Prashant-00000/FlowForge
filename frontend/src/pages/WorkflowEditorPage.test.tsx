import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { WorkflowEditorPage } from './WorkflowEditorPage'

const mocks = vi.hoisted(() => ({
  apiRequest: vi.fn(),
  role: 'owner',
  validation: {
    valid: true,
    topological_order: [] as string[],
    errors: [] as Array<{
      code: string
      message: string
      node_id: string | null
      edge_id: string | null
    }>,
  },
}))

vi.mock('../api/client', () => ({
  apiRequest: mocks.apiRequest,
  ApiError: class ApiError extends Error {
    status = 500
  },
}))

vi.mock('@xyflow/react', async () => {
  const React = await import('react')
  return {
    ReactFlowProvider: ({ children }: { children: React.ReactNode }) => children,
    ReactFlow: (props: {
      nodes: Array<{ id: string; data: { label: string } }>
      edges: Array<{ id: string }>
      onNodeClick: (event: unknown, node: { id: string }) => void
      onConnect: (connection: { source: string; target: string }) => void
    }) => React.createElement(
      'div',
      { 'data-testid': 'workflow-canvas' },
      ...props.nodes.map((node) => React.createElement(
        'button',
        {
          key: node.id,
          'data-testid': `canvas-node-${node.id}`,
          onClick: () => props.onNodeClick({}, node),
        },
        node.data.label,
      )),
      React.createElement(
        'button',
        {
          disabled: props.nodes.length < 2,
          onClick: () => props.onConnect({
            source: props.nodes[0].id,
            target: props.nodes[1].id,
          }),
        },
        'Connect first two nodes',
      ),
      React.createElement('span', { 'data-testid': 'edge-count' }, String(props.edges.length)),
    ),
    Background: () => null,
    Controls: () => null,
    Handle: () => null,
    MiniMap: () => null,
    Position: { Top: 'top', Bottom: 'bottom' },
    useReactFlow: () => ({ screenToFlowPosition: (position: { x: number; y: number }) => position }),
    addEdge: (edge: object, edges: object[]) => [...edges, edge],
  }
})

const catalog = [
  {
    type: 'manual_trigger',
    title: 'Manual Trigger',
    category: 'trigger',
    config_schema: { properties: {}, required: [] },
  },
  {
    type: 'end',
    title: 'End',
    category: 'control',
    config_schema: { properties: {}, required: [] },
  },
  {
    type: 'http_request',
    title: 'HTTP Request',
    category: 'action',
    config_schema: {
      properties: {
        method: { type: 'string', enum: ['GET', 'POST'], default: 'GET' },
        url: { type: 'string', title: 'Request URL' },
      },
      required: ['method', 'url'],
    },
  },
]

function renderEditor(role = 'owner') {
  mocks.role = role
  return render(
    <MemoryRouter initialEntries={['/workspaces/workspace-1/workflows/workflow-1']}>
      <Routes>
        <Route
          path="/workspaces/:workspaceId/workflows/:workflowId"
          element={<WorkflowEditorPage />}
        />
        <Route path="/workspaces/:workspaceId/workflows/:workflowId/versions/:versionNumber"
          element={<p>Published version route</p>} />
      </Routes>
    </MemoryRouter>,
  )
}

describe('WorkflowEditorPage', () => {
  afterEach(cleanup)

  beforeEach(() => {
    mocks.apiRequest.mockReset()
    mocks.validation = { valid: true, topological_order: [], errors: [] }
    mocks.apiRequest.mockImplementation(async (path: string, init?: RequestInit) => {
      if (path === '/workspaces/workspace-1') return { role: mocks.role }
      if (path.endsWith('/workflows/node-types')) return catalog
      if (path === '/workspaces/workspace-1/workflows/workflow-1') {
        return {
          id: 'workflow-1',
          workspace_id: 'workspace-1',
          name: 'Test workflow',
          description: '',
          status: 'draft',
          latest_version_number: null,
          draft_revision: 1,
          workflow_revision: 1,
          creator_name: 'Tester',
          created_at: '',
          updated_at: '',
          latest_published_version: null,
          draft: {
            id: 'version-1',
            workflow_id: 'workflow-1',
            version_number: 1,
            status: 'draft',
            revision: 1,
            created_by_id: 'user-1',
            created_by_name: 'Tester',
            published_by_id: null,
            published_by_name: null,
            published_at: null,
            created_at: '',
            updated_at: '',
            nodes: [],
            edges: [],
            variables: [],
          },
        }
      }
      if (path.endsWith('/draft') && init?.method === 'PUT') {
        const body = JSON.parse(String(init.body)) as {
          nodes: unknown[]
          edges: unknown[]
          expected_revision: number
        }
        return {
          id: 'workflow-1',
          workspace_id: 'workspace-1',
          name: 'Test workflow',
          description: '',
          status: 'draft',
          latest_version_number: null,
          draft_revision: body.expected_revision + 1,
          workflow_revision: 1,
          creator_name: 'Tester',
          created_at: '',
          updated_at: '',
          latest_published_version: null,
          draft: {
            id: 'version-1',
            workflow_id: 'workflow-1',
            version_number: 1,
            status: 'draft',
            revision: body.expected_revision + 1,
            nodes: body.nodes,
            edges: body.edges,
            variables: [],
          },
        }
      }
      if (path.endsWith('/validate')) return mocks.validation
      if (path.endsWith('/publish')) {
        return { version: { version_number: 1 } }
      }
      return {}
    })
  })

  it('adds nodes, supports undo and redo, connects and persists the graph through the API', async () => {
    renderEditor()
    await screen.findByRole('heading', { name: 'Node palette' })
    fireEvent.click(screen.getByRole('button', { name: /Manual Trigger/ }))
    fireEvent.click(screen.getByRole('button', { name: /^End/ }))
    expect(await screen.findAllByTestId(/^canvas-node-node-/)).toHaveLength(2)

    fireEvent.click(screen.getByRole('button', { name: 'Undo' }))
    await waitFor(() => expect(screen.getAllByTestId(/^canvas-node-node-/)).toHaveLength(1))
    fireEvent.click(screen.getByRole('button', { name: 'Redo' }))
    await waitFor(() => expect(screen.getAllByTestId(/^canvas-node-node-/)).toHaveLength(2))
    fireEvent.click(screen.getByRole('button', { name: 'Connect first two nodes' }))
    await waitFor(() => expect(screen.getByTestId('edge-count')).toHaveTextContent('1'))

    fireEvent.click(screen.getByRole('button', { name: 'Save draft' }))
    await waitFor(() => expect(mocks.apiRequest).toHaveBeenCalledWith(
      '/workspaces/workspace-1/workflows/workflow-1/draft',
      expect.objectContaining({ method: 'PUT' }),
    ))
    const saveCall = mocks.apiRequest.mock.calls.find((call) =>
      call[0] === '/workspaces/workspace-1/workflows/workflow-1/draft' && call[1]?.method === 'PUT')
    const savedPayload = JSON.parse(String(saveCall?.[1]?.body)) as {
      nodes: unknown[]
      edges: unknown[]
    }
    expect(savedPayload.nodes).toHaveLength(2)
    expect(savedPayload.edges).toHaveLength(1)
  })

  it('renders node configuration fields and reports validation errors', async () => {
    mocks.validation = {
      valid: false,
      topological_order: [],
      errors: [{
        code: 'terminal_missing',
        message: 'Workflow must contain an End node',
        node_id: null,
        edge_id: null,
      }],
    }
    renderEditor()
    await screen.findByRole('heading', { name: 'Node palette' })
    fireEvent.click(screen.getByRole('button', { name: /HTTP Request/ }))
    fireEvent.click(await screen.findByTestId(/^canvas-node-node-/))
    expect(screen.getByLabelText('Method')).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('Request URL'), {
      target: { value: 'https://api.example.test/items' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Validate' }))
    expect(await screen.findByText('terminal_missing')).toBeInTheDocument()
    expect(screen.getByText('Workflow must contain an End node')).toBeInTheDocument()
  })

  it('hides editing and publishing controls for read-only workspace roles', async () => {
    renderEditor('viewer')
    await screen.findByRole('heading', { name: 'Node palette' })
    expect(screen.getByRole('button', { name: /Manual Trigger/ })).toBeDisabled()
    expect(screen.queryByRole('button', { name: 'Save draft' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Publish' })).not.toBeInTheDocument()
  })
})
