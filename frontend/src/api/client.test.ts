import { afterEach, describe, expect, it, vi } from 'vitest'
import { apiRequest, setAccessToken } from './client'

describe('apiRequest', () => {
  afterEach(() => {
    setAccessToken(null)
    vi.restoreAllMocks()
  })

  it('refreshes the access token once and retries an expired request', async () => {
    setAccessToken('expired-access')
    const fetchMock = vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(new Response(JSON.stringify({ detail: 'expired' }), { status: 401 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({
        access_token: 'new-access',
        token_type: 'bearer',
        expires_in: 900,
        user: { id: 'user-id', email: 'person@example.com', full_name: 'Person', created_at: '' },
      }), { status: 200 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ id: 'workspace-id' }), { status: 200 }))

    const result = await apiRequest<{ id: string }>('/workspaces')
    expect(result.id).toBe('workspace-id')
    expect(fetchMock).toHaveBeenCalledTimes(3)
    const retryHeaders = new Headers(fetchMock.mock.calls[2][1]?.headers)
    expect(retryHeaders.get('Authorization')).toBe('Bearer new-access')
  })

  it('surfaces structured authentication errors from the API', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          detail: { code: 'invalid_credentials', message: 'Email or password is incorrect' },
        }),
        { status: 401 },
      ),
    )

    await expect(
      apiRequest('/auth/login', { method: 'POST', body: '{}' }, false),
    ).rejects.toMatchObject({
      message: 'Email or password is incorrect',
      status: 401,
      code: 'invalid_credentials',
    })
  })
})
