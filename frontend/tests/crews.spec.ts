import { expect, test, type Page } from '@playwright/test'
import { mockBackend } from './backend'
import type { Automation, CrewTemplate } from '../src/types'

const template: CrewTemplate = {
  slug: 'study-notes', name: 'Study notes crew', description: 'A guide with a quiz.',
  goal: 'Prepare a guide to SQL joins.', steps: ['researcher', 'exam-coach'], unavailable: [],
}
const item: Automation = {
  id: 89, name: template.name, goal: template.goal, steps: template.steps, model: '',
  trigger: 'manual', enabled: true, run_time: null, next_run_at: null, last_run_at: null,
  created_at: '2026-01-01T00:00:00Z', updated_at: '2026-01-01T00:00:00Z',
}

async function gallery(page: Page) {
  const writes = await mockBackend(page)
  await page.route('**/api/automations/', route => route.fulfill({ json: [] }))
  await page.route('**/api/templates/', route => route.fulfill({ json: [
    template,
    { ...template, slug: 'code-review', name: 'Code review crew',
      steps: ['code-builder', 'code-reviewer'], unavailable: ['code-builder'] },
  ] }))
  await page.goto('/')
  const browse = page.getByRole('button', { name: 'Crew templates', exact: true })
  const dialog = page.getByRole('dialog', { name: 'Crew templates' })
  const clone = dialog.getByRole('button', { name: 'Clone Study notes crew' })
  return { writes, browse, dialog, clone }
}

test('a crew selected on the canvas becomes an editable manual automation without starting a run', async ({ page }) => {
  const { writes, browse, dialog, clone } = await gallery(page)
  const copies: { csrf: string; body: unknown }[] = []
  await page.route('**/api/templates/study-notes/clone/', route => {
    const request = route.request()
    copies.push({ csrf: request.headers()['x-csrftoken'], body: request.postDataJSON() })
    return route.fulfill({ status: 201, json: item })
  })
  await browse.click()
  await expect(dialog).toBeVisible()
  await expect(dialog.getByRole('button', { name: 'Clone Code review crew' })).toBeDisabled()
  await expect(dialog).toContainText(/unavailable agents.*Code Builder/)
  await dialog.getByText('Example goal').first().click()
  await expect(dialog.getByText(template.goal).first()).toBeVisible()
  await clone.click()
  await expect(dialog).toHaveCount(0)
  await expect(page.getByRole('heading', { name: 'Edit automation' })).toBeVisible()
  await expect(page.getByRole('textbox', { name: 'Goal', exact: true })).toHaveValue(template.goal)
  await expect(page.getByLabel('Trigger / schedule')).toHaveValue('manual')
  await expect(page.getByLabel('Provider / model')).toHaveValue('')
  await expect(page.getByRole('heading', { name: template.name })).toBeVisible()
  expect(copies).toEqual([{ csrf: 'test-session-token', body: { idempotency_key: expect.stringMatching(/^[0-9a-f-]{36}$/) } }])
  expect(writes).toEqual([])
})

test('retrying a lost response reuses the same copy key and preserves an unsaved automation', async ({ page }) => {
  const { browse, dialog, clone } = await gallery(page)
  await page.getByRole('button', { name: 'Automations', exact: true }).click()
  const name = page.getByRole('textbox', { name: 'Name', exact: true })
  await name.fill('My own draft')
  const keys: string[] = []
  await page.route('**/api/templates/study-notes/clone/', route => {
    keys.push(route.request().postDataJSON().idempotency_key)
    if (keys.length === 1) return route.abort('failed')
    return route.fulfill({ status: 200, json: item })
  })
  await browse.click()
  await clone.click()
  await expect(dialog.getByRole('alert')).toContainText('Could not reach')
  await clone.click()
  await expect(page.getByRole('heading', { name: template.name })).toHaveCount(1)
  await expect(name).toHaveValue('My own draft')
  expect(keys).toHaveLength(2)
  expect(keys[0]).toBeTruthy()
  expect(keys[0]).toBe(keys[1])
})

test('invalid template data is rejected, mobile retry works and Escape closes the gallery', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 690 })
  const { browse, dialog, clone, writes } = await gallery(page)
  let failed = false
  await page.route('**/api/templates/', route => {
    if (failed) return route.fallback()
    return route.fulfill({ json: [{ ...template, slug: '../invalid' }] })
  })
  await browse.click()
  await expect(dialog.getByRole('alert')).toBeVisible()
  failed = true
  await dialog.getByRole('button', { name: 'Retry' }).click()
  await expect(clone).toBeEnabled()
  expect(await dialog.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true)
  expect(await clone.evaluate(el => el.getBoundingClientRect().height)).toBeGreaterThanOrEqual(44)
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)
  expect(writes).toEqual([])
})

test('expired sessions remove the gallery and never replay a refused clone', async ({ page }) => {
  const { browse, dialog, clone } = await gallery(page)
  let requests = 0
  await page.route('**/api/templates/study-notes/clone/', route => {
    requests++
    return route.fulfill({ status: 403, json: { detail: 'Session expired.' } })
  })
  await browse.click()
  await clone.click()
  await expect(page.getByRole('button', { name: 'Sign in', exact: true })).toBeVisible()
  await expect(dialog).toHaveCount(0)
  expect(requests).toBe(1)
})
