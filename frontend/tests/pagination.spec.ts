import { expect, test } from '@playwright/test'
import { mockBackend } from './backend'

test('execution history loads the next page', async ({ page }) => {
  await mockBackend(page)
  const row = { goal: 'Previous goal', status: 'done', created_at: '2026-01-01T00:00:00Z', finished_at: null }
  await page.route('**/api/runs/**', route => {
    const url = new URL(route.request().url())
    if (route.request().method() !== 'GET' || url.pathname !== '/api/runs/') return route.fallback()
    const offset = Number(url.searchParams.get('offset') || '0')
    const count = offset === 0 ? 50 : 2
    return route.fulfill({ json: Array.from({ length: count }, (_, i) => ({ ...row, id: 100 - offset - i })) })
  })
  await page.goto('/')
  await page.getByRole('button', { name: 'Executions', exact: true }).click()
  await page.getByRole('button', { name: 'Load more' }).click()
  await expect(page.getByRole('button', { name: 'Open run 49', exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Load more' })).toBeHidden()
})
