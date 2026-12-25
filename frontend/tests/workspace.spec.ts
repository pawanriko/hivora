import { readFile } from 'node:fs/promises'
import { expect, test, type Page } from '@playwright/test'
import { goal, mockBackend, openAdvanced } from './backend'

const button = (page: Page, name: string) => page.getByRole('button', { name, exact: true })
const input = (page: Page) => page.getByRole('textbox', { name: 'Goal' })
const execute = (page: Page) => button(page, 'Execute Workflow')

async function openSavedRun(page: Page) {
  await page.goto('/')
  await openAdvanced(page, 'Executions')
  await page.getByRole('button', { name: 'Open run 17', exact: true }).click()
  await expect(button(page, 'Approve')).toBeVisible()
}

test('execute sends a trimmed goal once and displays the assigned team and task output', async ({ page }) => {
  const posts = await mockBackend(page)
  await page.goto('/')
  await input(page).fill('  ' + goal + '  ')
  await execute(page).click()
  await expect(page.getByRole('progressbar', { name: 'Run progress' })).toHaveAttribute('aria-valuenow', '100')
  expect(posts).toEqual([{ path: '/api/runs/', body: { goal } }])
  const roster = page.getByRole('region', { name: 'Agents' })
  await expect(roster.getByRole('button')).toHaveCount(8)
  await expect(roster.getByRole('button', { name: 'Code Reviewer, done' })).toBeVisible()
  await expect(roster.getByRole('button', { name: 'Exam Coach, not selected' })).toBeVisible()
  await roster.getByRole('button', { name: 'Code Builder, done' }).click()
  const inspector = page.getByRole('complementary', { name: 'Node inspector' })
  await expect(inspector).toContainText('Brief for Code Builder')
  await inspector.getByRole('button', { name: /Output/ }).click()
  await expect(inspector.locator('pre')).toContainText('Mock output from Code Builder')
})

test('a failed write keeps the goal and reports the API error without retrying', async ({ page }) => {
  const posts = await mockBackend(page)
  let attempts = 0
  await page.route('**/api/runs/', route => {
    if (route.request().method() !== 'POST') return route.fallback()
    attempts++
    return route.fulfill({ status: 503, json: { detail: 'Unavailable agents: code-reviewer' } })
  })
  await page.goto('/')
  await input(page).fill(goal)
  await execute(page).click()
  await expect(page.getByRole('alert')).toContainText('Unavailable agents: code-reviewer')
  await expect(input(page)).toHaveValue(goal)
  await expect(execute(page)).toBeEnabled()
  expect(attempts).toBe(1)
  expect(posts).toEqual([])
})

for (const [action, status] of [['Approve', 'approved'], ['Reject', 'rejected']]) {
  test('execution history opens saved details and records ' + action + ' once', async ({ page }) => {
    const posts = await mockBackend(page)
    await openSavedRun(page)
    await expect(input(page)).toHaveValue(goal)
    await button(page, action).click()
    await expect(page.getByText(status, { exact: true })).toBeVisible()
    await expect(button(page, 'Approve')).toBeHidden()
    await expect(button(page, 'Reject')).toBeHidden()
    expect(posts).toEqual([{ path: '/api/approvals/53/' + action.toLowerCase() + '/', body: {} }])
  })
}

test('a 409 refreshes the decision already recorded in another session', async ({ page }) => {
  await mockBackend(page)
  await openSavedRun(page)
  // Simulate a competing user before this page sends its stale decision.
  await page.evaluate(() => fetch('/api/approvals/53/reject/', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}',
  }).then(response => response.json()))
  await button(page, 'Approve').click()
  await expect(page.getByRole('alert')).toContainText('This decision is final.')
  await expect(page.getByText('rejected', { exact: true })).toBeVisible()
  await expect(button(page, 'Approve')).toBeHidden()
})

test('downloaded report includes the original goal and final result', async ({ page }) => {
  await mockBackend(page)
  await openSavedRun(page)
  await button(page, 'Hide result').click()
  await expect(button(page, 'Download report')).toBeHidden()
  await button(page, 'Result & approvals').click()
  const ready = page.waitForEvent('download')
  await button(page, 'Download report').click()
  const download = await ready
  const report = await readFile(await download.path(), 'utf8')
  expect(report).toContain(goal)
  expect(report).toContain('No external actions were taken.')
})

test('theme survives a reload and both side panels can be restored', async ({ page }) => {
  await mockBackend(page)
  await page.goto('/')
  await button(page, 'Change theme').click()
  await page.getByText('Ocean', { exact: true }).click()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'ocean')
  await page.reload()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'ocean')
  for (const panel of ['sidebar', 'inspector']) {
    await button(page, 'Collapse ' + panel).click()
    await button(page, 'Expand ' + panel).click()
    await expect(button(page, 'Collapse ' + panel)).toBeVisible()
  }
})

test('invalid run detail cannot create an approval from another run', async ({ page }) => {
  const posts = await mockBackend(page)
  await page.route('**/api/runs/17/', route => route.fulfill({ json: {
    id: 17, goal, status: 'done', created_at: '2026-01-01T00:00:00Z', finished_at: null,
    final_result: 'Unexpected result', tasks: [],
    approvals: [{ id: 5, run: 99, status: 'pending', created_at: '2026-01-01T00:00:00Z', action: 'Deploy' }],
  } }))
  await page.goto('/')
  await openAdvanced(page, 'Executions')
  await page.getByRole('button', { name: 'Open run 17', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('Unexpected API response')
  await expect(button(page, 'Approve')).toBeHidden()
  expect(posts).toEqual([])
})

test('a queued response is polled to completion without another POST', async ({ page }) => {
  await mockBackend(page)
  let attempts = 0
  await page.route('**/api/runs/', route => {
    if (route.request().method() !== 'POST') return route.fallback()
    attempts++
    return route.fulfill({ status: 201, json: {
      id: 17, goal, status: 'queued', created_at: '2026-01-20T13:15:12Z', finished_at: null,
      tasks: [], final_result: '', approvals: [],
    } })
  })
  await page.goto('/')
  await input(page).fill(goal)
  await execute(page).click()
  const summary = page.getByRole('region', { name: 'Run summary' })
  await expect(summary).toContainText('Queued')
  await expect(summary).toContainText('Done')
  await expect(summary.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '100')
  expect(attempts).toBe(1)
})

test('agent catalog recovers after an unavailable backend', async ({ page }) => {
  const posts = await mockBackend(page)
  await page.route('**/api/agents/', route => route.abort('failed'))
  await page.goto('/')
  await expect(page.getByRole('alert')).toContainText('Could not reach the Hivora API')
  await page.unroute('**/api/agents/')
  await button(page, 'Retry').click()
  await expect(page.getByText('API connected')).toBeVisible()
  await expect(page.getByRole('alert')).toBeHidden()
  expect(posts).toEqual([])
})
