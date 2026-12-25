import { expect, test } from '@playwright/test'
import { mockBackend, openAdvanced } from './backend'

const kaiAgent = {
  id: 99, slug: 'kai-builder', name: 'Kai Builder', role: 'Website builder',
  icon: 'panels-top-left', description: 'Builds websites with Kai AI',
  model: 'kai', color: '#7ac9b1', enabled: true, sort_order: 99,
}
const html = '<!doctype html><html><body><h1>Cafe Aroma</h1>'
  + '<script>document.body.dataset.ran="yes"<\/script></body></html>'
const ts = '2026-01-20T13:15:12Z'

function kaiRun(status: string) {
  return {
    id: 17, goal: 'Ek website banao mere cafe ke liye', status,
    created_at: ts, finished_at: status === 'done' ? ts : null,
    approvals: [], final_result: status === 'done' ? 'Built with Kai.' : '',
    tasks: [{
      id: 70, agent: kaiAgent, wave: 1, sort_order: 0, title: 'Cafe website',
      instruction: 'Build it', status: status === 'done' ? 'done' : 'working',
      started_at: ts, finished_at: status === 'done' ? ts : null,
      output: 'Done', artifact: status === 'done' ? { kind: 'html', html } : null,
    }],
  }
}

test('run detail shows the Kai artifact in a sandboxed preview with download', async ({ page }) => {
  await mockBackend(page)
  await page.route('**/api/runs/17/', route => route.fulfill({ json: kaiRun('done') }))
  await page.goto('/')
  await openAdvanced(page, 'Executions')
  await page.getByRole('button', { name: 'Open run 17', exact: true }).click()
  const frame = page.locator('.run-summary iframe.artifact-frame')
  await expect(frame).toBeVisible()
  // Untrusted generated HTML: scripts may run, but in an opaque origin with
  // no navigation/popups/forms back into Hivora.
  await expect(frame).toHaveAttribute('sandbox', 'allow-scripts')
  await expect(frame).toHaveAttribute('srcdoc', html)
  await expect(page.frameLocator('.run-summary iframe.artifact-frame')
    .getByRole('heading', { name: 'Cafe Aroma' })).toBeVisible()
  const download = page.waitForEvent('download')
  await page.locator('.run-summary .artifact-actions')
    .getByRole('button', { name: 'Download HTML' }).click()
  expect((await download).suggestedFilename()).toBe('hivora-run-17-task-70.html')
  await page.locator('.run-summary .artifact-actions')
    .getByRole('button', { name: 'Open preview' }).click()
  const dialog = page.getByRole('dialog', { name: /Preview: Cafe website/ })
  await expect(dialog.locator('iframe')).toHaveAttribute('sandbox', 'allow-scripts')
  await page.keyboard.press('Escape')
  await expect(dialog).toBeHidden()
})

test('chat direct build shows a run card that polls to the preview', async ({ page }) => {
  await mockBackend(page)
  await page.route('**/api/automations/', route => route.fulfill({ json: [] }))
  await page.route('**/api/templates/', route => route.fulfill({ json: [] }))
  await page.route('**/api/automation-chat/', route => route.fulfill({
    status: 201,
    json: {
      reply: 'Kai Builder is building your website now.', mode: 'local-parser',
      provider: null, model: null, action: 'created', kind: 'run',
      automation: null, run: kaiRun('running'), changes: ['steps: kai-builder'],
    },
  }))
  await page.route('**/api/runs/17/', route => route.fulfill({ json: kaiRun('done') }))
  await page.goto('/')
  await page.getByRole('button', { name: 'Chat', exact: true }).click()
  const chat = page.getByRole('region', { name: 'Automation chat' })
  await chat.getByRole('button', { name: 'Ek website banao mere cafe ke liye' }).click()
  await expect(chat.getByText('Kai Builder build', { exact: true })).toBeVisible()
  await expect(chat.getByText('Kai Builder run #17')).toBeVisible()
  // Polling flips the card to done and the sandboxed preview appears inline.
  await expect(chat.locator('.chat-run-card iframe.artifact-frame'))
    .toHaveAttribute('sandbox', 'allow-scripts', { timeout: 8000 })
  await expect(chat.getByText(/done · powered by Kai AI/)).toBeVisible()
  await chat.getByRole('button', { name: 'Open run' }).click()
  await expect(page.locator('.run-summary iframe.artifact-frame')).toBeVisible()
})
