import { expect, test } from '@playwright/test'
import { mockBackend } from './backend'

test('splash shows Hivora welcome before the workspace', async ({ page }) => {
  await mockBackend(page)
  let release!: () => void
  const waiting = new Promise<void>(resolve => { release = resolve })
  await page.route('**/api/auth/session/', async route => {
    await waiting
    await route.fallback()
  })
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Hivora' })).toBeVisible()
  await expect(page.getByText('Welcome — your agents, one workspace.')).toBeVisible()
  release()
  await expect(page.locator('[data-node="orchestrator"]')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Sign in' })).toHaveCount(0)
})

test('new user gets onboarding wizard, then tour, and can skip', async ({ page }) => {
  await mockBackend(page)
  const patches: unknown[] = []
  await page.route('**/api/profile/', route => {
    if (route.request().method() === 'PATCH') {
      patches.push(route.request().postDataJSON())
      return route.fulfill({ json: {
        display_name: 'Pawan', answers: {}, onboarding_completed: true, tour_completed: false,
      } })
    }
    return route.fulfill({ json: {
      display_name: '', answers: {}, onboarding_completed: false, tour_completed: false,
    } })
  })
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'What should we call you?' })).toBeVisible({ timeout: 8000 })
  await page.getByLabel('Your name').fill('Pawan')
  await page.getByRole('button', { name: 'Continue' }).click()
  await expect(page.getByRole('heading', { name: 'Make Hivora yours' })).toBeVisible()
  await page.getByRole('button', { name: 'Coding', exact: true }).click()
  await page.getByRole('button', { name: 'Continue' }).click()
  await expect(page.getByRole('heading', { name: 'Connect a provider' })).toBeVisible()
  await expect(page.getByText('OpenRouter', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Finish setup' }).click()
  await expect(page.getByRole('dialog', { name: 'Hivora tour' })).toBeVisible()
  await expect(page.getByText('Step 1 of 5')).toBeVisible()
  await page.getByRole('button', { name: 'Skip tour' }).click()
  await expect(page.getByRole('dialog', { name: 'Hivora tour' })).toHaveCount(0)
  expect(patches.length).toBeGreaterThan(0)
})

test('connectors view lists free providers, coding tools and MCP form', async ({ page }) => {
  await mockBackend(page)
  await page.goto('/')
  await expect(page.locator('[data-node="orchestrator"]')).toBeVisible({ timeout: 8000 })
  await page.getByRole('button', { name: 'Connectors', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Free providers' })).toBeVisible()
  for (const label of ['OpenRouter', 'Gemini', 'Groq', 'Codex', 'ChatGPT', 'Cursor', 'Claude']) {
    await expect(page.getByText(label, { exact: true }).first()).toBeVisible()
  }
  await expect(page.getByRole('button', { name: 'Add provider' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Plugins & MCP servers' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Add connector' })).toBeVisible()
})
