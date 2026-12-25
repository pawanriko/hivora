import { expect, test } from '@playwright/test'
import { agents, mockBackend, openAdvanced } from './backend'

test('mobile trace displays task instructions, output, elapsed time and estimated usage', async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 800 })
  await mockBackend(page)
  const started_at = '2026-01-20T13:15:12Z'
  const finished_at = '2026-01-20T13:15:12.250Z'
  const usage = { prompt_tokens: 300, completion_tokens: 200, usage_calls: 1, estimated_cost_usd: '0.001' }
  await page.route('**/api/runs/17/', route => route.fulfill({ json: {
    id: 17, goal: 'Check notes', status: 'done', created_at: started_at, finished_at,
    approvals: [], final_result: 'Finished', ...usage, usd_per_million: '2',
    tasks: [{ id: 70, agent: agents[3], wave: 2, sort_order: 1, title: 'Check', instruction: 'Find gaps',
      status: 'done', started_at, finished_at, output: 'A'.repeat(500), ...usage }],
  } }))
  await page.goto('/')
  await openAdvanced(page, 'Executions')
  for (const name of ['Open run 17', 'Run trace']) {
    await page.getByRole('button', { name, exact: true }).click()
  }
  const dialog = page.getByRole('dialog', { name: /Trace and usage/ })
  await expect(dialog).toContainText('250 ms · Tokens 500 · Est. $0.001')
  await dialog.locator('summary').click()
  await expect(dialog.getByText('Find gaps')).toBeVisible()
  await expect(dialog.getByText('A'.repeat(500))).toBeVisible()
  expect(await dialog.evaluate(node => node.scrollWidth - node.clientWidth)).toBe(0)
  await page.keyboard.press('Escape')
  await expect(dialog).toBeHidden()
  await expect(page.locator('.trace-body')).toHaveCount(0)
})
