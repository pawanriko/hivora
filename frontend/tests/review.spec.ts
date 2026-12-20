import { expect, test } from '@playwright/test'
import { agents, mockBackend } from './backend'

test('unknown icon names cannot crash the workspace', async ({ page }) => {
  await mockBackend(page)
  await page.route('**/api/agents/', route => route.fulfill({
    json: agents.map(agent => agent.slug === 'orchestrator' ? { ...agent, icon: 'constructor' } : agent),
  }))
  const errors: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  await page.goto('/')
  await expect(page.locator('[data-node="orchestrator"]')).toBeVisible()
  expect(errors).toEqual([])
})

test('historical agents remain visible when disabled in the catalogue', async ({ page }) => {
  await mockBackend(page)
  await page.route('**/api/agents/', route => route.fulfill({
    json: agents.filter(agent => agent.slug !== 'code-reviewer'),
  }))
  await page.goto('/')
  await page.getByRole('button', { name: 'Executions', exact: true }).click()
  await page.getByRole('button', { name: /#17 Build a Django project/ }).click()
  await expect(page.locator('[data-node="code-reviewer"]')).toBeVisible()
  await page.locator('[data-node="code-reviewer"]').click()
  await expect(page.getByRole('complementary', { name: 'Node inspector' })).toContainText('Brief for Code Reviewer')
})

test('empty catalogue explains seeding and offers retry', async ({ page }) => {
  await mockBackend(page)
  await page.route('**/api/agents/', route => route.fulfill({ json: [] }))
  await page.goto('/')
  await expect(page.getByText('Agents not seeded')).toBeVisible()
  await expect(page.getByText(/Run the Django seed_agents command/)).toBeVisible()
  await expect(page.getByRole('button', { name: 'Retry', exact: true })).toBeVisible()
})

test('an approval response from another run cannot replace the current decision', async ({ page }) => {
  await mockBackend(page)
  await page.route('**/api/approvals/53/approve/', route => route.fulfill({
    json: { id: 53, run: 99, action: 'Accept the proposed plan', status: 'approved', created_at: '2026-01-01T00:00:00Z' },
  }))
  await page.goto('/')
  await page.getByRole('button', { name: 'Executions', exact: true }).click()
  await page.getByRole('button', { name: /#17 Build a Django project/ }).click()
  await page.getByRole('button', { name: 'Approve', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('Unexpected approval response')
  await expect(page.getByRole('button', { name: 'Approve', exact: true })).toBeVisible()
})
