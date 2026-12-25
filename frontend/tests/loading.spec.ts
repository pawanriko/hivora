import { expect, test } from '@playwright/test'
import { agents, mockBackend } from './backend'

for (const motion of ['reduce', 'no-preference'] as const) {
  test('content placeholders follow network requests with motion set to ' + motion, async ({ page }) => {
    await page.emulateMedia({ reducedMotion: motion })
    await mockBackend(page)
    const slow = async (path: string, json: unknown) => {
      let resolve!: () => void
      const ready = new Promise<void>(done => { resolve = done })
      await page.route('**/api/' + path, async route => {
        await ready
        await route.fulfill({ json })
      })
      return resolve
    }
    const placeholder = (name: string) => page.getByRole('status', { name, exact: true })
    const loadAgents = await slow('agents/', agents)
    const loadRuns = await slow('runs/', [])
    await page.goto('/')
    const loading = placeholder('Loading workflow')
    await expect(loading).toBeVisible()
    await expect(loading.locator('span').first()).toHaveCSS('animation-name',
      motion === 'reduce' ? 'none' : 'loading-pulse')
    loadAgents()
    await expect(loading).toHaveCount(0)
    await expect(page.locator('[data-node="orchestrator"]')).toBeVisible()
    const visit = (name: string) => page.getByRole('button', { name, exact: true }).click()
    await visit('Executions')
    await expect(placeholder('Loading executions')).toBeVisible()
    loadRuns()
    await expect(placeholder('Loading executions')).toHaveCount(0)
    for (const [view, path, label] of [
      ['Agents', 'agents/manage/', 'Loading agents'],
      ['Automations', 'automations/', 'Loading automations'],
      ['Providers', 'provider-connections/', 'Loading providers'],
      ['Connectors', 'connectors/', 'Loading connectors'],
      ['Audit', 'audit/**', 'Loading activity'],
    ]) {
      const loaded = await slow(path, [])
      await visit(view)
      await expect(placeholder(label)).toBeVisible()
      loaded()
      await expect(placeholder(label)).toHaveCount(0)
    }
  })
}
