import { randomUUID } from 'node:crypto'
import { expect, test } from '@playwright/test'
import { mockBackend } from './backend'

test('a webhook token is visible only on issue, rotation and removal require confirmation', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 810 })
  await mockBackend(page)
  const hook = '/api/webhooks/' + randomUUID() + '/'
  const now = new Date().toISOString()
  let token = ''
  await page.route('**/api/automations/', route => route.fulfill({ json: [{
    id: 5, name: 'Study group', goal: 'Plan a study session', model: '', steps: [],
    enabled: true, trigger: 'manual', run_time: null, last_run_at: null, next_run_at: null,
    created_at: now, updated_at: now,
  }] }))
  await page.route('**/api/automations/5/webhook/', route => {
    const method = route.request().method()
    if (method === 'GET') return route.fulfill({ json: { path: token ? hook : null } })
    expect(route.request().headers()['x-csrftoken']).toBeTruthy()
    if (method === 'DELETE') {
      token = ''
      return route.fulfill({ status: 204, body: '' })
    }
    token = randomUUID()
    return route.fulfill({ json: { path: hook, token } })
  })
  await page.goto('/')
  const click = (name: string) => page.getByRole('button', { name, exact: true }).click()
  await click('Automations')
  await click('Webhook')
  await click('Create webhook')
  const field = page.getByLabel('Webhook token', { exact: true })
  await expect(field).toBeVisible()
  await expect(field).toHaveValue(token)
  await expect(page.getByLabel('Webhook URL', { exact: true })).toHaveValue(new URL(hook, page.url()).href)
  expect(await page.locator('.auto-view').evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1)
  const first = token
  await click('Webhook')
  await click('Webhook')
  await expect(page.getByRole('button', { name: 'Rotate token' })).toBeVisible()
  await expect(field).toHaveCount(0)
  await click('Rotate token')
  expect(token).toBe(first)
  await click('Confirm rotation')
  await expect(field).toBeVisible()
  expect(token).not.toBe(first)
  await click('Hide token')
  await expect(field).toHaveCount(0)
  await click('Remove webhook')
  expect(token).toBeTruthy()
  await click('Confirm removal')
  await expect(page.getByRole('button', { name: 'Create webhook' })).toBeVisible()
  expect(token).toBe('')
})

test('opening Executions fetches runs queued externally since sign-in', async ({ page }) => {
  await mockBackend(page)
  const initial = page.waitForResponse(response => new URL(response.url()).pathname === '/api/runs/')
  await page.goto('/')
  await initial
  await page.route('**/api/runs/', route => route.fulfill({ json: [{
    id: 42, goal: 'External delivery', status: 'paused', created_at: new Date().toISOString(), finished_at: null,
  }] }))
  await page.getByRole('button', { name: 'Executions', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Open run 42' })).toBeEnabled()
})
