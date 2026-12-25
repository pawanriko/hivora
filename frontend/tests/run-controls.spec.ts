import { expect, test, type Page } from '@playwright/test'
import { agents, goal, mockBackend, openAdvanced } from './backend'
import type { ApprovalItem, RunDetail, Task } from '../src/types'

const timestamp = '2026-01-20T13:15:12Z'
const activeTask: Task = {
  id: 31, agent: agents[3], title: 'Compare databases', instruction: 'Compare SQLite and PostgreSQL.',
  status: 'pending', output: '', wave: 2, sort_order: 1, started_at: null, finished_at: null,
}
const gate: ApprovalItem = {
  id: 98, run: 17, task_id: 31, action: 'Review the research step', status: 'pending', created_at: timestamp,
}
const paused: RunDetail = {
  id: 17, goal, status: 'paused', created_at: timestamp, finished_at: null,
  final_result: '', tasks: [activeTask], approvals: [gate],
}
const button = (page: Page, name: string) => page.getByRole('button', { name, exact: true })
const box = (page: Page, name: string) => page.getByRole('textbox', { name, exact: true })

async function openRun(page: Page) {
  await page.goto('/')
  await openAdvanced(page, 'Executions')
  await button(page, 'Open run 17').click()
}

test('standalone limits block invalid pricing, send decimal rates, and display the stop reason', async ({ page }) => {
  const writes = await mockBackend(page)
  const posts: unknown[] = []
  const reason = 'Run stopped. Token limit reached (2,030 tokens used, limit 2,000).'
  await page.route('**/api/runs/', route => {
    if (route.request().method() !== 'POST') return route.fallback()
    posts.push(route.request().postDataJSON())
    return route.fulfill({ status: 201, json: {
      ...paused, status: 'failed', final_result: reason, approvals: [], token_limit: 2000,
    } })
  })
  await page.goto('/')
  await box(page, 'Goal').fill(goal)
  await page.getByText('Run limits & cost', { exact: true }).click()
  await box(page, 'Token limit').fill('2000')
  await box(page, 'Cost limit (USD)').fill('0.75')
  await button(page, 'Execute Workflow').click()
  await expect(page.getByRole('alert')).toContainText('positive price')
  expect(posts).toEqual([])
  await box(page, 'USD per million tokens').fill('1.50')
  await button(page, 'Execute Workflow').click()
  await expect(page.getByRole('region', { name: 'Run summary' })).toContainText(reason)
  await expect(button(page, 'Retry step')).toHaveCount(0)
  expect(posts).toEqual([{ goal, token_limit: 2000, cost_limit_usd: '0.75', usd_per_million: '1.50' }])
  expect(writes).toEqual([])
})

test('a saved automation keeps its limits and selected gates, and lets the user clear them', async ({ page }) => {
  await mockBackend(page)
  const saved = {
    id: 8, name: 'Weekly research', goal, steps: ['researcher'], approval_steps: ['researcher'],
    model: '', trigger: 'manual', enabled: true, run_time: null, token_limit: 3000,
    cost_limit_usd: '0.300000', usd_per_million: '1.200000', next_run_at: null, last_run_at: null,
    created_at: timestamp, updated_at: timestamp,
  }
  const writes: unknown[] = []
  await page.route('**/api/automations/', route => {
    if (route.request().method() === 'GET') return route.fulfill({ json: writes.length ? [saved] : [] })
    writes.push(route.request().postDataJSON())
    return route.fulfill({ status: 201, json: saved })
  })
  await page.route('**/api/automations/8/', route => {
    writes.push(route.request().postDataJSON())
    return route.fulfill({ json: { ...saved, ...route.request().postDataJSON() } })
  })
  await page.goto('/')
  await button(page, 'Automations').click()
  await box(page, 'Name').fill(saved.name)
  await box(page, 'Goal').fill(goal)
  await page.getByRole('checkbox', { name: 'Researcher', exact: true }).check()
  await page.getByRole('checkbox', { name: 'Pause before Researcher' }).check()
  await page.getByText('Run limits & cost', { exact: true }).click()
  await box(page, 'Token limit').fill('3000')
  await box(page, 'Cost limit (USD)').fill('0.3')
  await box(page, 'USD per million tokens').fill('1.2')
  await button(page, 'Create automation').click()
  await button(page, 'Edit').click()
  await expect(box(page, 'Token limit')).toHaveValue('3000')
  await expect(page.getByRole('checkbox', { name: 'Pause before Researcher' })).toBeChecked()
  await page.getByRole('checkbox', { name: /Researcher #1/ }).uncheck()
  await expect(page.getByRole('checkbox', { name: 'Pause before Researcher' })).toHaveCount(0)
  for (const field of ['Token limit', 'Cost limit (USD)', 'USD per million tokens']) await box(page, field).clear()
  await button(page, 'Save changes').click()
  await expect(page.getByText('Automation updated.')).toBeVisible()
  expect(writes).toEqual([
    expect.objectContaining({
      steps: ['researcher'], approval_steps: ['researcher'], token_limit: 3000, cost_limit_usd: '0.3', usd_per_million: '1.2',
    }),
    expect.objectContaining({ steps: [], approval_steps: [], token_limit: null, cost_limit_usd: null, usd_per_million: '0' }),
  ])
})

for (const action of ['approve', 'edit', 'reject'] as const) {
  test('paused step can ' + action + ' and refreshes the same run', async ({ page }) => {
    await mockBackend(page)
    if (action === 'edit') await page.setViewportSize({ width: 360, height: 800 })
    const decision = action === 'reject' ? 'reject' : 'approve'
    const requests: unknown[] = []
    const outcome = action === 'reject' ? 'Stopped after rejection.' : 'Research resumed.'
    const instruction = 'Use the current PostgreSQL manual.'
    const decided = { ...gate, status: decision === 'approve' ? 'approved' : 'rejected' }
    await page.route('**/api/runs/17/', route => route.fulfill({
      json: requests.length ? {
        ...paused, approvals: [decided], status: decision === 'approve' ? 'done' : 'failed', final_result: outcome,
      } : paused,
    }))
    await page.route('**/api/approvals/98/' + decision + '/', route => {
      requests.push(route.request().postDataJSON())
      return route.fulfill({ json: decided })
    })
    await openRun(page)
    const review = page.getByRole('region', { name: 'Step approval' })
    await expect(review).toContainText('Researcher')
    await expect(box(page, 'Step instruction')).toHaveValue(activeTask.instruction)
    if (action === 'edit') {
      await box(page, 'Step instruction').fill(instruction)
      await box(page, 'Step instruction').press('Control+Enter')
      await expect(review).toBeVisible()
      expect(await review.evaluate(element => element.scrollWidth <= element.clientWidth)).toBe(true)
    }
    if (action === 'approve') {
      await button(page, 'Hide result').click()
      await button(page, 'Run trace').click()
      await button(page, 'Close trace').click()
      await button(page, 'Result & approvals').click()
    }
    await button(page, { approve: 'Approve and resume', edit: 'Save edits and approve', reject: 'Reject step' }[action]).click()
    await expect(page.getByRole('region', { name: 'Run summary' })).toContainText(outcome)
    await expect(review).toHaveCount(0)
    expect(requests).toEqual([action === 'edit' ? { instruction } : {}])
  })
}

test('retry posts only the failed task, keeps the checkpoint and resumes polling', async ({ page }) => {
  const writes = await mockBackend(page)
  const earlier = { ...activeTask, id: 29, agent: agents[1], status: 'done', output: 'Completed first step' }
  const run = {
    ...paused, approvals: [], tasks: [earlier, { ...activeTask, status: 'failed', retryable: true }],
    status: 'failed', final_result: 'Temporary error',
  }
  const posts: unknown[] = []
  await page.route('**/api/runs/17/', route => route.fulfill({ json: run }))
  await page.route('**/api/runs/17/tasks/31/retry/', route => {
    posts.push({ body: route.request().postDataJSON(), method: route.request().method() })
    return route.fulfill({ status: 202, json: { ...run, status: 'queued', final_result: '' } })
  })
  await page.route('**/api/runs/17/events/**', route => route.fulfill({
    json: { cursor: 'c'.repeat(64), run: {
      ...run, status: 'done', tasks: [earlier, { ...activeTask, status: 'done' }], final_result: 'Checkpoint completed.',
    } },
  }))
  await openRun(page)
  await button(page, 'Retry step').click()
  await expect(page.getByRole('region', { name: 'Run summary' })).toContainText('Checkpoint completed.')
  await expect(button(page, 'Retry step')).toHaveCount(0)
  expect(posts).toEqual([{ body: {}, method: 'POST' }])
  expect(writes).toEqual([])
})
