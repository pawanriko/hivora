import { expect, test } from '@playwright/test'
import { mockBackend } from './backend'

const connection = {
  id: 5, kind: 'openrouter', name: '', base_url: '', model: '',
  enabled: true, has_key: true, key_hint: 'sk-••••3456',
  key_unreadable: false, stored_only: false,
  created_at: '2026-12-22T00:00:00Z', updated_at: '2026-12-22T00:00:00Z',
}

test('saving a provider key auto-tests it and Test key button stays beside it', async ({ page }) => {
  await mockBackend(page)
  let saved = false
  let testCalls = 0
  await page.route('**/api/provider-connections/', route => {
    if (route.request().method() === 'POST') {
      saved = true
      return route.fulfill({ status: 201, json: connection })
    }
    return route.fulfill({ json: saved ? [connection] : [] })
  })
  await page.route('**/api/provider-connections/5/test/', route => {
    testCalls += 1
    return route.fulfill({ json: {
      ok: true, provider: 'openrouter', model: 'openrouter/free',
      latency_ms: 321, prompt_tokens: 4, completion_tokens: 1,
      stored_only: false, error: null,
    } })
  })
  await page.goto('/')
  await expect(page.locator('[data-node="orchestrator"]')).toBeVisible({ timeout: 8000 })
  await page.getByRole('button', { name: 'Connectors', exact: true }).click()
  await page.getByLabel('OpenRouter API key').fill('sk-or-test-key-12345')
  await page.getByRole('button', { name: 'Connect', exact: true }).first().click()
  // Auto-test result appears without another click.
  await expect(page.getByText(/Key works · openrouter\/free · 321 ms/)).toBeVisible()
  expect(testCalls).toBe(1)
  // Manual Test button is right there for re-checking.
  const testButton = page.getByRole('button', { name: 'Test OpenRouter key' })
  await expect(testButton).toBeVisible()
  await testButton.click()
  await expect(page.getByText(/Key works/)).toBeVisible()
  expect(testCalls).toBe(2)
})

test('failed key test shows the exact reason inline', async ({ page }) => {
  await mockBackend(page)
  await page.route('**/api/provider-connections/', route =>
    route.fulfill({ json: [connection] }))
  await page.route('**/api/provider-connections/5/test/', route =>
    route.fulfill({ json: {
      ok: false, provider: 'openrouter', model: 'openrouter/free',
      latency_ms: 120, prompt_tokens: null, completion_tokens: null,
      stored_only: false,
      error: { code: 'authentication', message: 'HTTP 401', http_status: 401 },
    } }))
  await page.goto('/')
  await expect(page.locator('[data-node="orchestrator"]')).toBeVisible({ timeout: 8000 })
  await page.getByRole('button', { name: 'Connectors', exact: true }).click()
  await page.getByRole('button', { name: 'Test OpenRouter key' }).click()
  await expect(page.getByText(/HTTP 401 \(authentication · HTTP 401\)/)).toBeVisible()
})

const automation = {
  id: 9, name: 'Riko Test Delete Me', goal: 'Test goal', steps: [],
  model: 'openrouter', trigger: 'daily', enabled: false, run_time: '09:00',
  next_run_at: null, last_run_at: null,
  created_at: '2026-12-22T00:00:00Z', updated_at: '2026-12-22T00:00:00Z',
}

test('delete automation works with inline confirmation', async ({ page }) => {
  await mockBackend(page)
  let deleted = false
  await page.route('**/api/automations/', route =>
    route.fulfill({ json: deleted ? [] : [automation] }))
  await page.route('**/api/automations/9/', route => {
    if (route.request().method() === 'DELETE') {
      deleted = true
      return route.fulfill({ status: 204, body: '' })
    }
    return route.fulfill({ json: automation })
  })
  await page.goto('/')
  await expect(page.locator('[data-node="orchestrator"]')).toBeVisible({ timeout: 8000 })
  await page.getByRole('button', { name: 'Automations', exact: true }).click()
  await expect(page.getByText('Riko Test Delete Me')).toBeVisible()
  await expect(page.getByText(/Every day · 09:00 IST/)).toBeVisible()
  await page.getByRole('button', { name: 'Delete', exact: true }).click()
  await page.getByRole('button', { name: 'Confirm delete' }).click()
  await expect(page.getByText(/deleted/)).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Riko Test Delete Me' })).toHaveCount(0)
  expect(deleted).toBe(true)
})

test('daily automation form sends run_time', async ({ page }) => {
  await mockBackend(page)
  let payload: Record<string, unknown> | null = null
  await page.route('**/api/automations/', route => {
    if (route.request().method() === 'POST') {
      payload = route.request().postDataJSON()
      return route.fulfill({ status: 201, json: { ...automation, id: 10, name: 'Morning' } })
    }
    return route.fulfill({ json: [] })
  })
  await page.goto('/')
  await expect(page.locator('[data-node="orchestrator"]')).toBeVisible({ timeout: 8000 })
  await page.getByRole('button', { name: 'Automations', exact: true }).click()
  await page.getByLabel('Name').fill('Morning')
  await page.getByLabel('Goal').fill('Tech news summary')
  await page.getByLabel('Trigger / schedule').selectOption('daily')
  await page.getByLabel('Run time (IST)').fill('09:00')
  await page.getByRole('button', { name: 'Create automation' }).click()
  await expect(page.getByText('Automation created.')).toBeVisible()
  expect(payload).toMatchObject({ trigger: 'daily', run_time: '09:00' })
})

test('mobile chat explains edits in English and clears the automation before a new request', async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 800 })
  await mockBackend(page)
  await page.route('**/api/automations/', route => route.fulfill({ json: [automation] }))
  const messages: unknown[] = []
  await page.route('**/api/automation-chat/', route => {
    messages.push(route.request().postDataJSON())
    return route.fulfill({ json: {
      reply: 'Which topic should I use?', mode: 'local-parser', provider: null,
      model: null, action: 'clarify', automation: null, changes: [],
    } })
  })
  await page.goto('/')
  await page.getByRole('button', { name: 'Chat', exact: true }).click()
  const chat = page.getByRole('region', { name: 'Automation chat' })
  await expect(chat).toContainText('Describe a task')
  const editing = chat.getByLabel('Automation to edit')
  await editing.selectOption('9')
  await expect(chat).toContainText('What would you like to change')
  const reset = chat.getByRole('button', { name: 'New chat' })
  await expect.poll(() => reset.evaluate(button => button.clientHeight)).toBeGreaterThanOrEqual(42)
  await reset.click()
  await expect(editing).toHaveValue('')
  await expect(chat).toContainText('What should your new automation do?')
  const suggestion = chat.getByRole('button', { name: /Create weekly database study notes/ })
  await suggestion.click()
  await expect(chat).toContainText('Which topic should I use?')
  await expect(chat.getByText('Local parser', { exact: true })).toBeVisible()
  expect(messages).toEqual([{
    message: await suggestion.innerText(), idempotency_key: expect.any(String),
  }])
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360)
})
