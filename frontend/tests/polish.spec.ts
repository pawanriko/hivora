import { expect, test, type Page } from '@playwright/test'
import { mockBackend } from './backend'

async function palette(page: Page) {
  return page.evaluate(() => {
    const style = getComputedStyle(document.documentElement)
    const color = (token: string) => {
      const hex = style.getPropertyValue('--' + token).trim()
      if (!/^#[0-9a-f]{6}$/i.test(hex)) throw Error('Expected a solid color for ' + token)
      return [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16))
    }
    const luminance = (token: string) => color(token).reduce((sum, channel, i) => {
      const c = channel / 255
      return sum + [0.2126, 0.7152, 0.0722][i] *
        (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4)
    }, 0)
    const contrast = (fg: string, bg: string) => {
      const [a, b] = [luminance(fg), luminance(bg)].sort((x, y) => x - y)
      return (b + 0.05) / (a + 0.05)
    }
    const ratios = ['bg', 'surface', 'surface-2', 'surface-3'].flatMap(bg =>
      ['text', 'muted', 'subtle', 'accent', 'danger'].map(fg => contrast(fg, bg)))
    const rgb = (token: string) => 'rgb(' + color(token).join(', ') + ')'
    return {
      text: rgb('text'), danger: rgb('danger'), muted: rgb('muted'),
      minimum: Math.min(...ratios, contrast('accent-ink', 'accent')),
    }
  })
}

test('all six themes keep readable text and reserve the profile danger color for sign out', async ({ page }) => {
  await mockBackend(page)
  await page.route('**/api/auth/session/', route => route.fulfill({
    json: { authenticated: true, is_owner: false, username: 'member', csrfToken: 'test-session-token' },
  }))
  await page.goto('/')
  for (const theme of ['Dark', 'Light', 'Purple', 'Ocean', 'Sunset', 'Mono']) {
    await page.getByRole('button', { name: 'Change theme' }).click()
    await page.getByRole('button', { name: theme, exact: true }).click()
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme.toLowerCase())
    const colors = await palette(page)
    expect(colors.minimum, theme).toBeGreaterThanOrEqual(4.5)
    await page.getByRole('button', { name: /Profile:/ }).click()
    const menu = page.getByRole('group', { name: 'Profile' })
    for (const name of ['Setup & connectors', 'Replay tour', 'Regenerate recovery code']) {
      await expect(menu.getByRole('button', { name })).toHaveCSS('color', colors.text)
    }
    await expect(menu.getByRole('button', { name: 'Sign out' })).toHaveCSS('color', colors.danger)
    await page.keyboard.press('Escape')
  }
})

test('stored-only provider notices stay neutral while unreadable keys and removal stand out', async ({ page }) => {
  await mockBackend(page)
  await page.route('**/api/provider-connections/', route => route.fulfill({ json: [
    { id: 1, kind: 'codex', has_key: true, key_hint: '••••', stored_only: true },
    { id: 2, kind: 'groq', has_key: true, key_unreadable: true },
  ] }))
  await page.route('**/api/provider-connections/1/test/', route => route.fulfill({ json: {
    ok: false, stored_only: true, error: { code: 'stored_only', message: 'Key stored without testing.' },
  } }))
  await page.goto('/')
  await page.getByRole('navigation').getByRole('button', { name: 'Connectors' }).click()
  await page.getByRole('button', { name: 'Test Codex key' }).click()
  const colors = await palette(page)
  const info = page.getByText('Key stored without testing.')
  await expect(info).toHaveAttribute('role', 'status')
  await expect(info).toHaveCSS('color', colors.muted)
  await expect(page.getByText(/Key unreadable/)).toHaveCSS('color', colors.danger)
  await expect(page.getByRole('button', { name: 'Remove' }).first()).toHaveCSS('color', colors.danger)
})

test('narrow workspace keeps the profile visible, tap targets accessible and schedules in bounds', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 760 })
  await mockBackend(page)
  await page.route('**/api/automations/', route => route.fulfill({ json: [{
    id: 1, name: 'A'.repeat(120), goal: 'B'.repeat(4000), trigger: 'weekly', enabled: true,
    steps: [], model: '', next_run_at: null, last_run_at: null,
    created_at: '2026-01-02T00:00:00Z', updated_at: '2026-01-02T00:00:00Z',
  }] }))
  await page.goto('/')
  await expect(page.locator('.profile-button .profile-avatar')).toBeVisible()
  await expect(page.locator('.hv-tools')).toBeVisible()
  const nav = page.getByRole('navigation', { name: 'Workspace' })
  await expect(nav.locator('button').first()).toHaveCSS('font-size', '12px')
  for (const view of ['Workflow', 'Automations', 'Connectors', 'Executions']) {
    await nav.getByRole('button', { name: view, exact: true }).click()
    if (view === 'Automations') {
      await page.getByLabel('Trigger / schedule').selectOption('daily')
      await expect(page.getByLabel('Run time (IST)')).toBeVisible()
      await expect(page.getByRole('button', { name: 'Delete', exact: true })).toHaveCSS('color', (await palette(page)).danger)
      expect(await page.locator('.auto-view').evaluate(el => el.scrollWidth - el.clientWidth)).toBe(0)
    }
    const small = await page.locator('.app-shell button:visible:not(.hv-node), .auto-step:visible').evaluateAll(buttons =>
      buttons.filter(button => {
        const box = button.getBoundingClientRect()
        return box.height < 44 || box.width < 44
      }).map(button => button.getAttribute('aria-label') || button.textContent))
    expect(small, view).toEqual([])
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320)
  }
})
