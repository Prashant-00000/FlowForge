import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { LoginPage } from './LoginPage'

const { login, authError } = vi.hoisted(() => ({
  login: vi.fn(),
  authError: { value: null as string | null },
}))

vi.mock('../auth/auth-context', () => ({
  useAuth: () => ({ login, error: authError.value }),
}))

describe('LoginPage', () => {
  beforeEach(() => {
    login.mockReset()
    authError.value = null
  })

  it('submits the entered credentials and navigates after success', async () => {
    login.mockResolvedValue(undefined)
    render(
      <MemoryRouter initialEntries={['/login']}>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route path="/workspaces" element={<p>Workspace selection</p>} />
        </Routes>
      </MemoryRouter>,
    )

    fireEvent.change(screen.getByLabelText('Email address'), {
      target: { value: 'person@example.com' },
    })
    fireEvent.change(screen.getByLabelText('Password'), {
      target: { value: 'long-password-value' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Sign in' }))

    await waitFor(() => expect(login).toHaveBeenCalledWith({
      email: 'person@example.com',
      password: 'long-password-value',
    }))
    expect(await screen.findByText('Workspace selection')).toBeInTheDocument()
  })

  it('displays a session error returned by the auth provider', () => {
    authError.value = 'Authentication service is temporarily unavailable'
    render(<MemoryRouter><LoginPage /></MemoryRouter>)
    expect(screen.getByRole('alert')).toHaveTextContent(
      'Authentication service is temporarily unavailable',
    )
  })
})
