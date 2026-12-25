import { randomUUID } from 'node:crypto'
import { expect, test, type Page } from '@playwright/test'

async function guest(page: Page) {
  const otherRequests: string[] = []
  await page.route('**/api/**', route => {
    const path = new URL(route.request().url()).pathname
    if (path === '/api/auth/session/') return route.fulfill({ json: {
      authenticated: false, username: null, csrfToken: randomUUID(),
    } })
    otherRequests.push(path)
    return route.abort()
  })
  return otherRequests
}

test('a public visitor can explore a crew and choose sign-up without private requests', async ({ page }) => {
  const requests = await guest(page)
  await page.goto('/')
  await expect(page.getByRole('heading', { name: /Turn a goal into an AI workflow/i })).toBeVisible()
  await expect(page.getByLabel('Username')).toHaveCount(0)
  const example = page.getByRole('button', { name: 'Code review', exact: true })
  await example.click()
  await expect(example).toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByRole('region', { name: 'Workflow examples' })).toContainText('Review notes and tests')
  await page.getByRole('button', { name: 'Get started', exact: true }).click()
  await expect(page).toHaveURL(/\/signup$/)
  await expect(page.getByRole('heading', { name: 'Create your workspace' })).toBeVisible()
  await page.goBack()
  await expect(page.getByRole('button', { name: 'Sign in', exact: true })).toBeVisible()
  expect(requests).toEqual([])
})

test('HTML includes a loading message and link preview before React starts', async ({ page }) => {
  await page.route('**/src/main.tsx*', route => route.abort())
  await page.goto('/')
  await expect(page.getByText(/Loading Hivora/i)).toBeVisible()
  await expect(page.locator('meta[name="description"]')).toHaveAttribute('content', /agent|workflow/i)
  for (const field of ['title', 'description', 'url', 'image']) {
    await expect(page.locator('meta[property="og:' + field + '"]'))
      .toHaveAttribute('content', ['image', 'url'].includes(field) ? /^https:\/\// : /\S/)
  }
})

test.describe('without JavaScript', () => {
  test.use({ javaScriptEnabled: false })
  test('the homepage explains how to access Hivora', async ({ page }) => {
    await page.goto('/')
    // Playwright's text engine skips <noscript>, even with scripting disabled.
    const fallback = page.locator('noscript')
    await expect(fallback).toBeVisible()
    expect(await fallback.innerText()).toContain('JavaScript')
  })
})

test('mobile visitors can show and hide each password without submitting', async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 780 })
  const requests = await guest(page)
  await page.goto('/')
  const signIn = page.getByRole('button', { name: 'Sign in', exact: true })
  await expect(signIn).toBeVisible()
  await expect.poll(() => signIn.evaluate(button => button.clientHeight)).toBeGreaterThanOrEqual(42)
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360)
  await signIn.click()
  await expect(page).toHaveURL(/\/signin$/)
  const password = page.getByLabel('Password', { exact: true })
  const value = randomUUID()
  await password.fill(value)
  const show = page.getByRole('button', { name: 'Show password', exact: true })
  await expect.poll(() => show.evaluate(button => button.clientHeight)).toBeGreaterThanOrEqual(42)
  await show.click()
  await expect(password).toHaveAttribute('type', 'text')
  await page.getByRole('button', { name: 'Hide password', exact: true }).click()
  await expect(password).toHaveAttribute('type', 'password')
  await expect(password).toHaveValue(value)
  await page.getByRole('button', { name: 'Create account', exact: true }).click()
  await expect(password).toHaveValue('')
  const confirm = page.getByLabel('Confirm password', { exact: true })
  await show.click()
  await expect(confirm).toHaveAttribute('type', 'password')
  await page.getByRole('button', { name: 'Show confirm password' }).click()
  await expect(confirm).toHaveAttribute('type', 'text')
  await expect(password).toHaveAttribute('type', 'text')
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360)
  expect(requests).toEqual([])
})

test('credential errors hide account existence while server failures give separate advice', async ({ page }) => {
  await guest(page)
  const errors = [
    { status: 401, detail: 'No such user.' },
    { status: 401, detail: 'Password rejected.' },
    { status: 500, detail: 'Internal diagnostic data.' },
  ]
  let attempt = 0
  await page.route('**/api/auth/login/', route => {
    const { status, detail } = errors[attempt++]
    return route.fulfill({ status, json: { detail } })
  })
  await page.goto('/signin')
  const alert = page.getByRole('alert')
  let credentialsMessage = ''
  for (const [index, error] of errors.entries()) {
    await page.getByLabel('Username').fill('user' + index)
    await page.getByLabel('Password', { exact: true }).fill(randomUUID())
    const response = page.waitForResponse('**/api/auth/login/')
    await page.getByRole('button', { name: 'Sign in', exact: true }).click()
    await response
    await expect(alert).toContainText(error.status === 401 ? /incorrect|invalid/i : /server/i)
    await expect(alert).not.toContainText(error.detail)
    if (index === 0) credentialsMessage = await alert.innerText()
    if (index === 1) await expect(alert).toHaveText(credentialsMessage)
  }
  expect(attempt).toBe(errors.length)
  await expect(page.getByRole('button', { name: 'Forgot password?' })).toBeVisible()
})
