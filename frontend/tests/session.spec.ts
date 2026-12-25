import { randomUUID } from 'node:crypto'
import { expect, test } from '@playwright/test'
import { mockBackend } from './backend'

test('session gate blocks workspace reads until sign in and rotates the token on logout', async ({ page }) => {
  await mockBackend(page)
  const password = randomUUID()
  const writes: string[] = []
  const reads: string[] = []
  await page.route('**/api/**', route => {
    const request = route.request()
    const path = new URL(request.url()).pathname
    const anonymous = { authenticated: false, username: null, csrfToken: 'initial', oauth: { google: true, github: false } }
    if (path === '/api/auth/session/') return route.fulfill({ json: anonymous })
    if (path === '/api/auth/login/' || path === '/api/auth/logout/') {
      writes.push(path + ':' + request.headers()['x-csrftoken'])
      if (path === '/api/auth/logout/') return route.fulfill({ json: anonymous })
      const form = request.postDataJSON()
      if (form.username !== 'owner' || form.password !== password) {
        return route.fulfill({ status: 401, json: { detail: 'Invalid credentials.' } })
      }
      return route.fulfill({ json: { authenticated: true, username: 'owner', csrfToken: 'rotated' } })
    }
    reads.push(path)
    return route.fallback()
  })
  await page.goto('/')
  const login = page.getByRole('button', { name: 'Sign in', exact: true })
  await login.click()
  await page.getByLabel('Username').fill('owner')
  await page.getByLabel('Password', { exact: true }).fill(randomUUID())
  await login.click()
  await expect(page.getByRole('alert')).toContainText(/incorrect|invalid/i)
  await expect(page.locator('[data-node]')).toHaveCount(0)
  expect(reads).toEqual([])
  await page.getByLabel('Password', { exact: true }).fill(password)
  await login.click()
  await expect(page.locator('[data-node="orchestrator"]')).toBeVisible()
  await page.getByRole('button', { name: /Profile:/ }).click()
  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(login).toBeVisible()
  await expect(page.getByRole('link', { name: 'Continue with Google' })).toHaveAttribute('href', '/api/auth/oauth/google/start/')
  await expect(page.getByRole('link', { name: 'Continue with GitHub' })).toBeDisabled()
  await expect(page.locator('.oauth-note')).toContainText('GitHub sign-in is disabled')
  await expect(page.locator('[data-node]')).toHaveCount(0)
  expect(writes).toEqual(['/api/auth/login/:initial', '/api/auth/login/:initial', '/api/auth/logout/:rotated'])
  const storage = await page.evaluate(() => JSON.stringify([localStorage, sessionStorage]))
  expect(storage).not.toContain(password)
  expect(storage).not.toContain('rotated')
})

test('expired session removes private data and does not replay a refused write', async ({ page }) => {
  await mockBackend(page)
  let attempts = 0
  await page.route('**/api/runs/', route => {
    if (route.request().method() !== 'POST') return route.fallback()
    attempts++
    return route.fulfill({ status: 403, json: { detail: 'Expired session.' } })
  })
  await page.goto('/')
  await page.getByRole('textbox', { name: 'Goal' }).fill('Write revision notes')
  await page.getByRole('button', { name: 'Execute Workflow', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Sign in', exact: true })).toBeVisible()
  await expect(page.locator('[data-node]')).toHaveCount(0)
  expect(attempts).toBe(1)
})

test('session retry restores a signed-in workspace after a connection error', async ({ page }) => {
  await mockBackend(page)
  await page.route('**/api/auth/session/', route => route.abort('failed'))
  await page.goto('/')
  const retry = page.getByRole('button', { name: 'Retry', exact: true })
  await expect(retry).toBeVisible()
  await expect(page.locator('[data-node]')).toHaveCount(0)
  await page.unroute('**/api/auth/session/')
  await retry.click()
  await expect(page.locator('[data-node="orchestrator"]')).toBeVisible()
})

test('an unconfirmed logout rechecks the session without resubmitting', async ({ page }) => {
  await mockBackend(page)
  let attempts = 0
  await page.route('**/api/auth/logout/', route => {
    attempts++
    return route.abort('failed')
  })
  await page.goto('/')
  await page.getByRole('button', { name: /Profile:/ }).click()
  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(page.getByRole('alert')).toContainText('You are still signed in')
  await expect(page.locator('[data-node="orchestrator"]')).toBeVisible()
  expect(attempts).toBe(1)
})

test('public signup creates an account and opens the workspace', async ({ page }) => {
  await mockBackend(page)
  const code = randomUUID()
  const password = randomUUID()
  const writes: string[] = []
  await page.route('**/api/**', route => {
    const request = route.request()
    const path = new URL(request.url()).pathname
    if (path === '/api/auth/session/') {
      return route.fulfill({ json: { authenticated: false, username: null, csrfToken: 'initial' } })
    }
    if (path === '/api/auth/signup/') {
      writes.push(path + ':' + request.headers()['x-csrftoken'])
      const form = request.postDataJSON()
      if (form.username === 'taken') {
        return route.fulfill({ status: 409, json: { detail: 'That username is already taken.' } })
      }
      return route.fulfill({ json: {
        authenticated: true, username: form.username, csrfToken: 'rotated', is_owner: false,
        recovery_code: code,
      } })
    }
    return route.fallback()
  })
  await page.goto('/')
  await page.getByRole('button', { name: 'Create account', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Create your workspace' })).toBeVisible()
  await page.getByLabel('Username').fill('taken')
  await page.getByLabel('Email', { exact: true }).fill('newuser@example.com')
  await page.getByLabel('Password', { exact: true }).fill(password)
  await page.getByLabel('Confirm password', { exact: true }).fill(password)
  await page.getByRole('button', { name: 'Create account', exact: true }).last().click()
  await expect(page.getByRole('alert')).toContainText(/already taken/i)
  await page.getByLabel('Username').fill('newuser')
  await page.getByLabel('Password', { exact: true }).fill(password)
  await page.getByLabel('Confirm password', { exact: true }).fill(password + 'x')
  await page.getByRole('button', { name: 'Create account', exact: true }).last().click()
  await expect(page.getByRole('alert')).toContainText(/do not match/i)
  await page.getByLabel('Confirm password', { exact: true }).fill(password)
  await page.getByRole('button', { name: 'Create account', exact: true }).last().click()
  await expect(page.getByRole('dialog')).toContainText(code)
  await page.getByRole('button', { name: 'I’ve saved my code' }).click()
  await expect(page.getByText(code)).toHaveCount(0)
  await expect(page.locator('[data-node="orchestrator"]')).toBeVisible()
  expect(writes).toEqual(['/api/auth/signup/:initial', '/api/auth/signup/:initial'])
})

test('missing OAuth setup leaves password sign-in available after callback failure', async ({ page }) => {
  await page.route('**/api/auth/session/', route => route.fulfill({ json: {
    authenticated: false, username: null, csrfToken: randomUUID(), oauth: { google: false, github: false },
  } }))
  await page.goto('/?auth_error=google')
  await expect(page.getByRole('alert')).toContainText('Google sign-in did not work')
  await expect(page.locator('.oauth-note')).toContainText('server setup is incomplete')
  for (const name of ['Google', 'GitHub']) {
    const link = page.getByRole('link', { name: 'Continue with ' + name })
    await expect(link).toBeDisabled()
    expect(await link.getAttribute('href')).toBeNull()
  }
  await expect(page.getByRole('button', { name: 'Sign in', exact: true })).toBeEnabled()
})
