import { expect, test } from '@playwright/test'

test('runs a published workflow and reloads its persisted output', async ({ page, request }) => {
  test.setTimeout(120_000)
  const suffix = `${Date.now()}-${Math.random().toString(16).slice(2)}`
  const email = `phase4-execution-${suffix}@example.com`
  const password = 'phase-four-test-password-2026'
  const workflowName = `Executable workflow ${suffix}`
  const apiBaseUrl = process.env.PLAYWRIGHT_API_BASE_URL ?? 'http://localhost:8000'

  const registration = await request.post(`${apiBaseUrl}/api/v1/auth/register`, {
    data: { email, full_name: 'Phase Four Runner', password },
  })
  expect(registration.status()).toBe(201)
  const auth = await registration.json() as { access_token: string }
  const headers = { Authorization: `Bearer ${auth.access_token}` }

  const workspace = await request.post(`${apiBaseUrl}/api/v1/workspaces`, {
    headers,
    data: { name: `Execution workspace ${suffix}` },
  })
  expect(workspace.status()).toBe(201)
  const workspaceState = await workspace.json() as { id: string }
  const workflowsUrl = `${apiBaseUrl}/api/v1/workspaces/${workspaceState.id}/workflows`
  const workflow = await request.post(workflowsUrl, {
    headers,
    data: { name: workflowName, description: '' },
  })
  expect(workflow.status()).toBe(201)
  const workflowState = await workflow.json() as { id: string }
  const workflowUrl = `${workflowsUrl}/${workflowState.id}`

  const draft = await request.put(`${workflowUrl}/draft`, {
    headers,
    data: {
      nodes: [
        {
          id: 'trigger',
          type: 'manual_trigger',
          label: 'Start',
          config: {},
          position: { x: 100, y: 100 },
        },
        {
          id: 'finish',
          type: 'end',
          label: 'Finish',
          config: {},
          position: { x: 340, y: 100 },
        },
      ],
      edges: [{ id: 'start-finish', source: 'trigger', target: 'finish' }],
      variables: [],
      expected_revision: 1,
    },
  })
  expect(draft.status()).toBe(200)
  const savedDraft = await draft.json() as { draft: { revision: number } }
  const publication = await request.post(`${workflowUrl}/publish`, {
    headers,
    data: { expected_revision: savedDraft.draft.revision },
  })
  expect(publication.status()).toBe(200)

  await page.goto('/login')
  await page.getByLabel('Email address').fill(email)
  await page.getByLabel('Password').fill(password)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('heading', { name: 'Your workspaces' }))
    .toBeVisible({ timeout: 30_000 })

  const editorUrl = `/workspaces/${workspaceState.id}/workflows/${workflowState.id}`
  await page.goto(editorUrl)
  await expect(page.getByLabel('Workflow name')).toHaveValue(workflowName, { timeout: 30_000 })
  await page.getByLabel('Run input (JSON object)').fill('{"customer_id":"demo-42"}')
  await page.getByRole('button', { name: 'Run workflow' }).click()

  await expect(page).toHaveURL(/\/executions\/[^/]+$/, { timeout: 30_000 })
  await expect(page.getByRole('heading', { name: workflowName })).toBeVisible({ timeout: 30_000 })
  const status = page.locator('.execution-details .status-pill').first()
  await expect(status).toHaveText('succeeded', { timeout: 15_000 })
  await expect(page.getByText('"customer_id": "demo-42"').first()).toBeVisible()
  await page.reload()
  await expect(page.getByRole('heading', { name: workflowName })).toBeVisible({ timeout: 30_000 })
  await expect(page.locator('.execution-details .status-pill').first()).toHaveText('succeeded', {
    timeout: 15_000,
  })

  const executionId = page.url().split('/').pop()
  await page.getByRole('link', { name: 'Executions' }).click()
  await expect(page.getByRole('heading', { name: workflowName })).toBeVisible({ timeout: 30_000 })
  await page.getByLabel('Search executions').fill(executionId?.slice(0, 8) ?? '')
  await expect(page.getByRole('table').getByText('succeeded')).toBeVisible({ timeout: 15_000 })
})
