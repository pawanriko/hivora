import { expect, test, type Page } from '@playwright/test'
import { agents, goal, mockBackend, openAdvanced } from './backend'
import type { ManagedAgent } from '../src/types'

const button = (page: Page, name: string) => page.getByRole('button', { name, exact: true })
const row = { id: 17, goal, status: 'done', created_at: '2026-01-20T13:15:12Z', finished_at: null }

test('search and status filters reach the server together', async ({ page }) => {
  await mockBackend(page)
  await page.route('**/api/runs/**', route => {
    const params = new URL(route.request().url()).searchParams
    const matches = params.get('search') === 'ER & SQL' && params.get('status') === 'failed'
    return route.fulfill({ json: matches ? [{ ...row, id: 42, goal: 'ER & SQL', status: 'failed' }] : [row] })
  })
  await page.goto('/')
  await openAdvanced(page, 'Executions')
  await page.getByLabel('Search executions').fill('ER & SQL')
  await page.getByLabel('Status filter').selectOption('failed')
  await expect(button(page, 'Open run 42')).toBeVisible()
  await expect(button(page, 'Open run 17')).toBeHidden()
})

test('terminal runs require confirmation and active runs cannot be deleted', async ({ page }) => {
  await mockBackend(page)
  const deletions: string[] = []
  await page.route('**/api/runs/**', route => {
    const req = route.request()
    if (req.method() === 'DELETE') {
      deletions.push(new URL(req.url()).pathname + ':' + req.headers()['x-csrftoken'])
      return route.fulfill({ status: 204 })
    }
    const active = { ...row, id: 18, status: 'running' }
    return route.fulfill({ json: deletions.length ? [active] : [active, row] })
  })
  await page.goto('/')
  await openAdvanced(page, 'Executions')
  await expect(button(page, 'Delete 18')).toBeDisabled()
  await button(page, 'Delete 17').click()
  await button(page, 'Cancel').click()
  expect(deletions).toEqual([])
  await button(page, 'Delete 17').click()
  await button(page, 'Confirm delete').click()
  await expect(button(page, 'Open run 17')).toBeHidden()
  await expect(button(page, 'Open run 18')).toBeVisible()
  expect(deletions).toEqual(['/api/runs/17/:test-session-token'])
})

test('rerun submits one empty request and opens the new execution', async ({ page }) => {
  await mockBackend(page)
  const bodies: unknown[] = []
  await page.route('**/api/runs/17/rerun/', route => {
    bodies.push(route.request().postDataJSON())
    return route.fulfill({ status: 201, json: {
      ...row, id: 18, final_result: 'A separate fresh result.', tasks: [], approvals: [],
    } })
  })
  await page.goto('/')
  await openAdvanced(page, 'Executions')
  await button(page, 'Rerun 17').click()
  await expect(page.getByRole('textbox', { name: 'Goal' })).toHaveValue(goal)
  await expect(page.getByText('A separate fresh result.')).toBeVisible()
  expect(bodies).toEqual([{}])
})

test('agent creation generates a slug and editing preserves agent identity', async ({ page }) => {
  await mockBackend(page)
  const roster: ManagedAgent[] = agents.map(a => ({ ...a, system_prompt: 'Instructions for ' + a.name }))
  const writes: { method: string; path: string; token: string; data: Partial<ManagedAgent> }[] = []
  await page.route('**/api/agents/manage/**', route => {
    const req = route.request()
    if (req.method() === 'GET') return route.fulfill({ json: roster })
    const data = req.postDataJSON()
    const method = req.method()
    writes.push({ method, path: new URL(req.url()).pathname, token: req.headers()['x-csrftoken'], data })
    if (method === 'POST') roster.push({ ...data, id: 9 })
    else Object.assign(roster[8], data)
    return route.fulfill({ status: method === 'POST' ? 201 : 200, json: roster[8] })
  })
  await page.goto('/')
  await openAdvanced(page, 'Agents')
  await button(page, 'New agent').click()
  await page.getByLabel('Name', { exact: true }).fill('Audio Editor')
  await expect(page.getByLabel('Slug')).toHaveValue('audio-editor')
  await page.getByLabel('Role', { exact: true }).fill('Editor')
  await page.getByLabel('Description').fill('Plans sound effects')
  await page.getByLabel('System prompt').fill('Create a cue list.')
  await button(page, 'Save agent').click()
  await expect(button(page, 'Edit Audio Editor')).toBeVisible()
  await expect(page.getByLabel('Slug')).toBeDisabled()
  await page.getByLabel('Enabled').uncheck()
  await button(page, 'Save agent').click()
  await expect(button(page, 'Edit Audio Editor')).toContainText('Disabled')
  expect(writes).toHaveLength(2)
  expect(writes[0]).toMatchObject({
    method: 'POST', path: '/api/agents/manage/', token: 'test-session-token',
    data: { slug: 'audio-editor', name: 'Audio Editor', system_prompt: 'Create a cue list.' },
  })
  expect(writes[1]).toMatchObject({
    method: 'PATCH', path: '/api/agents/manage/audio-editor/', token: 'test-session-token',
    data: { enabled: false },
  })
  expect(writes[1].data).toEqual({ enabled: false })
})

test('changing a flag never writes a redacted prompt back to the server', async ({ page }) => {
  await mockBackend(page)
  const roster: ManagedAgent[] = agents.map(a => ({ ...a, system_prompt: '[REDACTED]' }))
  const writes: unknown[] = []
  await page.route('**/api/agents/manage/**', route => {
    const request = route.request()
    if (request.method() === 'GET') return route.fulfill({ json: roster })
    const changes = request.postDataJSON()
    writes.push(changes)
    Object.assign(roster[0], changes)
    return route.fulfill({ json: roster[0] })
  })
  await page.goto('/')
  await openAdvanced(page, 'Agents')
  await expect(page.getByLabel('System prompt')).toHaveValue('[REDACTED]')
  await page.getByLabel('Enabled').uncheck()
  await button(page, 'Save agent').click()
  await expect(button(page, 'Edit Orchestrator')).toContainText('Disabled')
  expect(writes).toEqual([{ enabled: false }])
})
