import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { RunWorkflowControl } from './RunWorkflowControl'

const mocks = vi.hoisted(() => ({ apiRequest: vi.fn() }))
vi.mock('../api/client', () => ({ apiRequest: mocks.apiRequest }))

function Location() {
  const location = useLocation()
  return <p data-testid="location">{location.pathname}</p>
}

function renderControl(role: string, versionNumber: number | null = 3) {
  return render(
    <MemoryRouter initialEntries={['/workspaces/workspace-1/workflows/workflow-1']}>
      <RunWorkflowControl workspaceId="workspace-1" workflowId="workflow-1"
        versionNumber={versionNumber} role={role} />
      <Location />
      <Routes>
        <Route path="/workspaces/:workspaceId/workflows/:workflowId/executions/:executionId"
          element={<p>Execution opened</p>} />
      </Routes>
    </MemoryRouter>,
  )
}

describe('RunWorkflowControl', () => {
  beforeEach(() => {
    mocks.apiRequest.mockReset()
    mocks.apiRequest.mockResolvedValue({ id: 'execution-1' })
  })
  afterEach(cleanup)

  it('only shows run controls to workspace roles allowed to run published workflows', () => {
    renderControl('viewer')
    expect(screen.queryByRole('button', { name: 'Run workflow' })).not.toBeInTheDocument()
    cleanup()
    renderControl('operator')
    expect(screen.getByRole('button', { name: 'Run workflow' })).toBeInTheDocument()
    cleanup()
    renderControl('owner', null)
    expect(screen.queryByRole('button', { name: 'Run workflow' })).not.toBeInTheDocument()
  })

  it('rejects invalid JSON and non-object JSON before sending a request', async () => {
    renderControl('administrator')
    const input = screen.getByLabelText('Run input (JSON object)')
    fireEvent.change(input, { target: { value: '{broken' } })
    fireEvent.click(screen.getByRole('button', { name: 'Run workflow' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('valid JSON')
    expect(mocks.apiRequest).not.toHaveBeenCalled()

    fireEvent.change(input, { target: { value: '[]' } })
    fireEvent.click(screen.getByRole('button', { name: 'Run workflow' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('JSON object')
    expect(mocks.apiRequest).not.toHaveBeenCalled()
  })

  it('posts the selected published version, object input and idempotency key then opens the execution', async () => {
    renderControl('owner')
    fireEvent.change(screen.getByLabelText('Run input (JSON object)'), {
      target: { value: '{"customer_id": 42}' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Run workflow' }))
    await screen.findByText('Execution opened')
    await waitFor(() => expect(mocks.apiRequest).toHaveBeenCalledOnce())
    const [path, init] = mocks.apiRequest.mock.calls[0] as [string, RequestInit]
    expect(path).toBe('/workspaces/workspace-1/workflows/workflow-1/executions')
    expect(JSON.parse(String(init.body))).toEqual({ version_number: 3, input: { customer_id: 42 } })
    expect(new Headers(init.headers).get('Idempotency-Key')).toBeTruthy()
  })
})
