import { expect, test } from '@playwright/test'
import type { APIRequestContext } from '@playwright/test'

async function invitationToken(
  request: APIRequestContext,
  recipient: string,
): Promise<string> {
  for (let attempt = 0; attempt < 30; attempt += 1) {
    const listResponse = await request.get('http://127.0.0.1:8025/api/v1/messages')
    expect(listResponse.ok()).toBeTruthy()
    const { messages } = await listResponse.json() as {
      messages: Array<{ ID?: string; Id?: string; id?: string }>
    }

    for (const item of messages) {
      const messageId = item.ID ?? item.Id ?? item.id
      if (!messageId) continue
      const detailResponse = await request.get(
        `http://127.0.0.1:8025/api/v1/message/${messageId}`,
      )
      if (!detailResponse.ok()) continue
      const detail = await detailResponse.json() as {
        To?: Array<{ Address?: string }>
        Text?: string
      }
      if (!detail.To?.some(({ Address }) => Address?.toLowerCase() === recipient.toLowerCase())) {
        continue
      }
      const body = detail.Text ?? ''
      const match = body.match(/\/invitations\/accept#token=([A-Za-z0-9_-]+)/)
      if (match) return match[1]
    }
    await new Promise((resolve) => setTimeout(resolve, 100))
  }
  throw new Error(`Invitation email was not received for ${recipient}`)
}

test('completes profile, password, workspace, invitation and team management flows', async ({
  page,
  browser,
  request,
}) => {
  const suffix = `${Date.now()}-${Math.random().toString(16).slice(2)}`
  const ownerEmail = `phase2-owner-${suffix}@example.com`
  const guestEmail = `phase2-guest-${suffix}@example.com`
  const password = 'phase-two-test-password-93'

  await page.goto('/register')
  await page.getByLabel('Full name').fill('Phase Two Owner')
  await page.getByLabel('Email address').fill(ownerEmail)
  await page.getByLabel('Password').fill(password)
  await page.getByRole('button', { name: 'Create account' }).click()

  await expect(page.getByRole('heading', { name: 'Your workspaces' })).toBeVisible()
  await page.getByLabel('Workspace name').fill('Phase Two Workspace')
  await page.getByRole('button', { name: 'Create workspace' }).click()
  await page.getByRole('link', { name: 'Open workspace' }).click()
  await expect(page.getByText('owner', { exact: true }).first()).toBeVisible()

  await page.getByLabel('Email address').fill(guestEmail)
  await page.getByLabel('Workspace role').selectOption('viewer')
  await page.getByRole('button', { name: 'Create invitation' }).click()
  await expect(page.getByRole('status')).toContainText(`Invitation email sent to ${guestEmail}`)
  const token = await invitationToken(request, guestEmail)

  const guestContext = await browser.newContext()
  const guestPage = await guestContext.newPage()
  await guestPage.goto('/register')
  await guestPage.getByLabel('Full name').fill('Phase Two Guest')
  await guestPage.getByLabel('Email address').fill(guestEmail)
  await guestPage.getByLabel('Password').fill(password)
  await guestPage.getByRole('button', { name: 'Create account' }).click()
  await expect(guestPage.getByRole('heading', { name: 'Your workspaces' })).toBeVisible()
  await guestPage.goto(`/invitations/accept#token=${token}`)
  await expect(guestPage.getByLabel('Invitation token')).toHaveValue(token)
  await expect(guestPage).toHaveURL('http://localhost:8080/invitations/accept')
  await guestPage.getByRole('button', { name: 'Accept invitation' }).click()
  await expect(guestPage.getByRole('heading', { name: 'Your workspaces' })).toBeVisible()
  await guestPage.getByRole('link', { name: 'Open workspace' }).click()
  await expect(guestPage.getByText('viewer', { exact: true }).first()).toBeVisible()
  await expect(guestPage.getByRole('heading', { name: 'Invite a member' })).toHaveCount(0)
  await expect(guestPage.getByRole('button', { name: 'Remove' })).toHaveCount(0)

  await page.reload()
  const guestRow = page.locator('.member-row').filter({ hasText: guestEmail })
  await expect(guestRow).toBeVisible()
  await guestRow.getByLabel(`Role for ${guestEmail}`).selectOption('operator')
  await expect(guestRow.getByLabel(`Role for ${guestEmail}`)).toHaveValue('operator')
  page.once('dialog', (dialog) => dialog.accept())
  await guestRow.getByRole('button', { name: 'Remove' }).click()
  await expect(page.getByText(guestEmail)).toHaveCount(0)

  await page.goto('/profile')
  await page.getByLabel('Full name').fill('Updated Phase Two Owner')
  await page.getByRole('button', { name: 'Save profile' }).click()
  await expect(page.getByRole('status')).toHaveText('Profile updated.')
  await page.getByLabel('Current password').fill(password)
  await page.getByLabel('New password').fill('updated-phase-two-password-94')
  await page.getByRole('button', { name: 'Update password' }).click()
  await expect(page.getByRole('status')).toHaveText(
    'Password updated. Other sessions were revoked.',
  )

  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(page.getByRole('heading', { name: 'Welcome back' })).toBeVisible()
  await page.getByLabel('Email address').fill(ownerEmail)
  await page.getByLabel('Password').fill(password)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('alert')).toHaveText('Email or password is incorrect')
  await page.getByLabel('Email address').fill(ownerEmail)
  await page.getByLabel('Password').fill('updated-phase-two-password-94')
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('heading', { name: 'Your workspaces' })).toBeVisible()
  await guestContext.close()
})
