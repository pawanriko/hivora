import { readFile } from 'node:fs/promises'
import { expect, test, type Page } from '@playwright/test'
import { agents, goal, mockBackend } from './backend'
import type { RunDetail, Task } from '../src/types'

const button = (page: Page, name: string) => page.getByRole('button', { name, exact: true })
const timestamp = '2026-01-20T13:15:12Z'
const task: Task = {
  id: 67, agent: agents[1], title: 'Deliver code', instruction: 'Write code',
  status: 'done', output: 'Completed specialist output', wave: 2, sort_order: 1,
  started_at: timestamp, finished_at: timestamp, prompt_tokens: 20, completion_tokens: 5,
}
const done: RunDetail = {
  id: 17, goal, status: 'done', created_at: timestamp, finished_at: timestamp,
  tasks: [task], final_result: 'Finished live result',
  approvals: [], prompt_tokens: 120, completion_tokens: 30,
}
const queued: RunDetail = {
  ...done, status: 'queued', finished_at: null, tasks: [], final_result: '',
  prompt_tokens: null, completion_tokens: null,
}
const working: RunDetail = {
  ...queued, status: 'running', tasks: [{ ...task, status: 'working', output: '', finished_at: null }],
}

async function execute(page: Page) {
  await page.goto('/')
  await page.getByRole('textbox', { name: 'Goal' }).fill(goal)
  await button(page, 'Execute Workflow').click()
}

async function openRun(page: Page) {
  await page.goto('/')
  await button(page, 'Executions').click()
  await button(page, 'Open run 17').click()
}

test('provider smoke sends one authenticated fixed-provider diagnostic and reports zero or missing usage', async ({ page }) => {
  await mockBackend(page)
  const calls: { method: string; body: unknown; csrf: string }[] = []
  let release!: () => void
  const ready = new Promise<void>(resolve => { release = resolve })
  await page.route('**/api/providers/smoke/', async route => {
    const request = route.request()
    calls.push({ method: request.method(), body: request.postDataJSON(), csrf: request.headers()['x-csrftoken'] })
    await ready
    await route.fulfill({ json: {
      ok: true, provider: 'gemini', model: 'gemini-3.5-flash-lite', latency_ms: 42,
      prompt_tokens: 0, completion_tokens: null, error: null,
    } })
  })
  await page.goto('/')
  await button(page, 'Providers').click()
  await page.getByRole('combobox', { name: 'Provider', exact: true }).selectOption('gemini')
  await button(page, 'Test provider').click()
  await expect(button(page, 'Testing…')).toBeDisabled()
  await expect(page.getByRole('combobox', { name: 'Provider', exact: true })).toBeDisabled()
  release()
  const panel = page.getByRole('region', { name: 'Provider check' })
  await expect(panel.getByRole('status')).toContainText('Connection verified')
  await expect(panel).toContainText('gemini-3.5-flash-lite')
  await expect(panel).toContainText('42 ms')
  await expect(panel.locator('dd')).toHaveText(['gemini', 'gemini-3.5-flash-lite', '42 ms', '0', 'not reported', 'not reported'])
  expect(calls).toEqual([{ method: 'POST', body: { provider: 'gemini' }, csrf: 'test-session-token' }])
  await expect(button(page, 'Test provider')).toBeEnabled()
})

test('provider diagnostic presents exact safe error and does not retry or fall back automatically', async ({ page }) => {
  await mockBackend(page)
  const requests: unknown[] = []
  await page.route('**/api/providers/smoke/', route => {
    requests.push(route.request().postDataJSON())
    return route.fulfill({ json: {
      ok: false, provider: 'groq', model: 'openai/gpt-oss-20b', latency_ms: 8,
      prompt_tokens: null, completion_tokens: null,
      error: { code: 'rate_limited', message: 'HTTP 429', http_status: 429 },
    } })
  })
  await page.goto('/')
  await button(page, 'Providers').click()
  await button(page, 'Test provider').click()
  const panel = page.getByRole('region', { name: 'Provider check' })
  await expect(panel.getByRole('alert')).toContainText('Connection failed')
  await expect(panel.getByRole('alert')).toContainText('rate_limited · HTTP 429')
  await expect(panel).toContainText('openai/gpt-oss-20b')
  await expect(button(page, 'Test provider')).toBeEnabled()
  expect(requests).toEqual([{ provider: 'auto' }])
})

test('a denied diagnostic discards the owner view and does not replay the request', async ({ page }) => {
  await mockBackend(page)
  let count = 0
  await page.route('**/api/providers/smoke/', route => {
    count++
    return route.fulfill({ status: 403, json: { detail: 'Session expired.' } })
  })
  await page.goto('/')
  await button(page, 'Providers').click()
  await button(page, 'Test provider').click()
  await expect(button(page, 'Sign in')).toBeVisible()
  await expect(page.getByRole('region', { name: 'Provider check' })).toHaveCount(0)
  expect(count).toBe(1)
})

test('live run updates task status and output using cursors, keeps a single submit, and refreshes usage history', async ({ page }) => {
  await mockBackend(page)
  let writes = 0
  let detailReads = 0
  let historyReads = 0
  const cursors: (string | null)[] = []
  const first = 'a'.repeat(64)
  const last = 'b'.repeat(64)
  let release!: () => void
  const finish = new Promise<void>(resolve => { release = resolve })
  await page.route('**/api/runs/', route => {
    if (route.request().method() === 'POST') {
      writes++
      return route.fulfill({ status: 201, json: queued })
    }
    historyReads++
    return route.fulfill({ json: [done] })
  })
  await page.route('**/api/runs/17/', route => {
    detailReads++
    return route.fulfill({ json: done })
  })
  await page.route(/\/api\/runs\/17\/events\//, async route => {
    cursors.push(new URL(route.request().url()).searchParams.get('cursor'))
    if (cursors.length === 1) return route.fulfill({ json: { cursor: first, run: working } })
    if (cursors.length === 2) return route.fulfill({ json: { cursor: first, run: null } })
    await finish
    return route.fulfill({ json: { cursor: last, run: done } })
  })
  await execute(page)
  const roster = page.getByRole('region', { name: 'Agents' })
  await expect(roster.getByRole('button', { name: 'Code Builder, working', exact: true })).toBeVisible()
  const summary = page.getByRole('region', { name: 'Run summary' })
  await expect(summary).toContainText('Running')
  await expect(summary).toContainText('not reported')
  release()
  await expect(roster.getByRole('button', { name: 'Code Builder, done', exact: true })).toBeVisible()
  await expect(summary).toContainText('Finished live result')
  await expect(summary).toContainText('Prompt 120 · Completion 30')
  await roster.getByRole('button', { name: 'Code Builder, done', exact: true }).click()
  const inspector = page.getByRole('complementary', { name: 'Node inspector' })
  await expect(inspector.locator('dd')).toHaveText(['done', 'groq', '#17', '2', '20', '5', '25'])
  await inspector.getByRole('button', { name: /Output/ }).click()
  await expect(inspector.locator('pre')).toContainText('Completed specialist output')
  await button(page, 'Executions').click()
  await expect(page.getByText('Total tokens 150 · Prompt 120 · Completion 30', { exact: true })).toBeVisible()
  expect(writes).toBe(1)
  expect(detailReads).toBe(0)
  expect(cursors).toEqual([null, first, first])
  expect(historyReads).toBeGreaterThanOrEqual(2)
})

test('live events failure degrades to detail polling and resumes after a transient read error', async ({ page }) => {
  await mockBackend(page)
  let eventCalls = 0
  let detailCalls = 0
  let writes = 0
  await page.route('**/api/runs/', route => {
    if (route.request().method() !== 'POST') return route.fallback()
    writes++
    return route.fulfill({ status: 201, json: queued })
  })
  await page.route(/\/api\/runs\/17\/events\//, route => {
    eventCalls++
    return route.fulfill({ status: 503, json: { detail: 'Event channel unavailable' } })
  })
  await page.route('**/api/runs/17/', route => {
    detailCalls++
    if (detailCalls === 1) return route.fulfill({ status: 503, json: { detail: 'Temporary gateway error' } })
    return route.fulfill({ json: done })
  })
  await execute(page)
  await expect(page.getByRole('region', { name: 'Run summary' })).toContainText('Finished live result', { timeout: 12_000 })
  expect(writes).toBe(1)
  expect(eventCalls).toBe(1)
  expect(detailCalls).toBe(2)
})

test('missing token totals and individual values remain unknown in history and inspector', async ({ page }) => {
  await mockBackend(page)
  const partial: RunDetail = {
    ...done, prompt_tokens: 120, completion_tokens: null,
    tasks: [{ ...task, prompt_tokens: 0, completion_tokens: null }],
  }
  await page.route('**/api/runs/', route => route.fulfill({ json: [partial] }))
  await page.route('**/api/runs/17/', route => route.fulfill({ json: partial }))
  await page.goto('/')
  await button(page, 'Executions').click()
  await expect(page.getByText('Total tokens not reported · Prompt 120 · Completion not reported')).toBeVisible()
  await button(page, 'Open run 17').click()
  const inspector = page.getByRole('complementary', { name: 'Node inspector' })
  await expect(inspector).toContainText('Total tokens')
  await expect(inspector.locator('dd')).toContainText(['120', 'not reported'])
  await page.getByRole('region', { name: 'Agents' }).getByRole('button', { name: 'Code Builder, done', exact: true }).click()
  await expect(inspector.locator('dd')).toHaveText(['done', 'groq', '#17', '2', '0', 'not reported', 'not reported'])
})

test('audit pagination uses newest-first API slices, expands details and refreshes from zero', async ({ page }) => {
  await mockBackend(page)
  const entries = Array.from({ length: 51 }, (_, i) => ({
    id: 51 - i, event: i ? 'login' : 'run_finished', created_at: timestamp,
    details: i ? { user_id: 1 } : { run_id: 17, status: 'done' },
  }))
  const offsets: number[] = []
  await page.route(/\/api\/audit\//, route => {
    const url = new URL(route.request().url())
    const offset = Number(url.searchParams.get('offset'))
    expect(url.searchParams.get('limit')).toBe('50')
    offsets.push(offset)
    return route.fulfill({ json: entries.slice(offset, offset + 50) })
  })
  await page.goto('/')
  await button(page, 'Audit').click()
  const log = page.getByRole('region', { name: 'Audit log' })
  await expect(log.locator('summary')).toHaveCount(50)
  await expect(log.locator('summary').first()).toContainText('#51')
  await log.locator('summary').first().click()
  await expect(log.locator('pre').first()).toBeVisible()
  await expect(log.locator('pre').first()).toContainText('"run_id": 17')
  await button(page, 'Load more').click()
  await expect(log.locator('summary')).toHaveCount(51)
  await expect(log.locator('summary').last()).toContainText('#1')
  await button(page, 'Refresh').click()
  await expect(log.locator('summary')).toHaveCount(50)
  expect(offsets[0]).toBe(0)
  expect(offsets.slice(-2)).toEqual([50, 0])
})

test('exports download the authorized server JSON and Markdown including task and token data', async ({ page }) => {
  await mockBackend(page)
  const snapshot = { ...done, approvals: [{ id: 4, run: 17, action: 'Review only', status: 'approved', created_at: timestamp }] }
  const formats: string[] = []
  await page.route('**/api/runs/17/', route => route.fulfill({ json: done }))
  await page.route(/\/api\/runs\/17\/export\//, route => {
    const format = new URL(route.request().url()).searchParams.get('format')
    formats.push(format ?? '')
    expect(route.request().method()).toBe('GET')
    if (format === 'json') return route.fulfill({ json: snapshot })
    return route.fulfill({ contentType: 'text/markdown; charset=utf-8', body: '# server report\nCompleted specialist output\nPrompt 120\nCompletion 30\nReview only' })
  })
  await openRun(page)
  const jsonReady = page.waitForEvent('download')
  await button(page, 'Download JSON').click()
  const json = await jsonReady
  expect(json.suggestedFilename()).toBe('hivora-run-17.json')
  expect(JSON.parse(await readFile(await json.path(), 'utf8'))).toEqual(snapshot)
  const mdReady = page.waitForEvent('download')
  await button(page, 'Download report').click()
  const md = await mdReady
  expect(md.suggestedFilename()).toBe('hivora-run-17.md')
  expect(await readFile(await md.path(), 'utf8')).toContain('# server report\nCompleted specialist output\nPrompt 120\nCompletion 30\nReview only')
  expect(formats).toEqual(['json', 'md'])
})

test('legacy export fallback preserves instructions, per-task usage, and indents CR-delimited model text', async ({ page }) => {
  await mockBackend(page)
  const snapshot: RunDetail = {
    ...done, goal: 'Safe goal\r# embedded goal',
    tasks: [{
      ...task, instruction: 'Keep instructions', output: 'First line\r<img src=x>\r\n# heading',
      prompt_tokens: null, known_prompt_tokens: 20, completion_tokens: 5, usage_calls: 2,
    }],
    approvals: [{ id: 4, run: 17, action: 'Review only\r# action', status: 'approved', created_at: timestamp }],
  }
  await page.route('**/api/runs/17/', route => route.fulfill({ json: snapshot }))
  await openRun(page)
  const ready = page.waitForEvent('download')
  await button(page, 'Download report').click()
  const file = await ready
  const text = await readFile(await file.path(), 'utf8')
  expect(text).toContain('    Safe goal\n    # embedded goal')
  expect(text).toContain('    Keep instructions')
  expect(text).toContain('    First line\n    <img src=x>\n    # heading')
  expect(text).toContain('Prompt tokens: not reported (reported subtotal: 20)')
  expect(text).toContain('Completion tokens: 5')
  expect(text).toContain('Recorded logical provider calls: 2')
  expect(text).toContain('    Review only\n    # action')
  expect(text).not.toContain('\r')
  await expect(page.getByText('Server export unavailable. Downloaded the displayed snapshot.')).toBeVisible()
})

test('denied report download signs the user out without downloading a fallback', async ({ page }) => {
  await mockBackend(page)
  let count = 0
  let downloads = 0
  page.on('download', () => { downloads++ })
  await page.route(/\/api\/runs\/17\/export\//, route => {
    count++
    return route.fulfill({ status: 403, json: { detail: 'Session expired' } })
  })
  await openRun(page)
  await button(page, 'Download report').click()
  await expect(button(page, 'Sign in')).toBeVisible()
  expect(count).toBe(1)
  expect(downloads).toBe(0)
})
