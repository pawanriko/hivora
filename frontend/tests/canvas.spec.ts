import { expect, test, type Locator } from '@playwright/test'
import { mockBackend } from './backend'

const position = (node: Locator) => node.evaluate(element => ({
  x: (element as HTMLElement).offsetLeft,
  y: (element as HTMLElement).offsetTop,
}))

test.beforeEach(async ({ page }) => {
  await mockBackend(page)
  await page.goto('/')
  await expect(page.locator('[data-node]')).toHaveCount(10)
})

test('drag changes one node, persists after reload and reset restores the layout', async ({ page }) => {
  const node = page.locator('[data-node="researcher"]')
  const original = await position(node)
  await node.hover()
  const box = (await node.boundingBox())!
  await page.mouse.down()
  await page.mouse.move(box.x + box.width / 2 + 35, box.y + box.height / 2 + 30, { steps: 6 })
  await page.mouse.up()
  await expect.poll(() => position(node)).not.toEqual(original)
  const moved = await position(node)
  await page.reload()
  await expect.poll(() => position(node)).toEqual(moved)
  await page.getByRole('group', { name: 'Canvas controls' })
    .getByRole('button', { name: 'Reset layout' }).click()
  await expect.poll(() => position(node)).toEqual(original)
})

test('canvas clicks and keyboard selection inspect the corresponding agent', async ({ page }) => {
  const inspector = page.getByRole('complementary', { name: 'Node inspector' })
  await page.locator('[data-node="game-dev"]').click()
  await expect(inspector).toContainText('Backend profile for Game Dev')
  const designer = page.locator('[data-node="ui-designer"]')
  await designer.press('Enter')
  await expect(inspector).toContainText('Backend profile for UI Designer')
  const before = await position(designer)
  await designer.press('ArrowRight')
  await expect.poll(async () => (await position(designer)).x).toBeGreaterThan(before.x)
})

test('zoom and pan change the camera, fit restores the full workflow', async ({ page }) => {
  const plane = page.getByRole('group', { name: 'Workflow canvas' })
  const controls = page.getByRole('group', { name: 'Canvas controls' })
  const node = page.locator('[data-node="orchestrator"]')
  const original = (await node.boundingBox())!
  await controls.getByRole('button', { name: 'Zoom in' }).click()
  await expect.poll(async () => (await node.boundingBox())!.width).toBeGreaterThan(original.width)
  const box = (await plane.boundingBox())!
  const start = (await node.boundingBox())!
  await page.mouse.move(box.x + 8, box.y + 8)
  await page.mouse.down()
  await page.mouse.move(box.x + 48, box.y + 8, { steps: 5 })
  await page.mouse.up()
  await expect.poll(async () => (await node.boundingBox())!.x).toBeCloseTo(start.x + 40, 0)
  await controls.getByRole('button', { name: 'Fit view' }).click()
  await expect.poll(async () => (await node.boundingBox())!.x).toBeCloseTo(original.x, 0)
})

for (const width of [360, 768, 1280]) {
  test('workflow fits at ' + width + 'px without horizontal page overflow', async ({ page }) => {
    await page.setViewportSize({ width, height: 800 })
    const plane = page.getByRole('group', { name: 'Workflow canvas' })
    await expect(plane).toBeVisible()
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width)
    await expect.poll(() => plane.evaluate(element => {
      const frame = element.getBoundingClientRect()
      return Array.from(element.querySelectorAll('[data-node]')).every(node => {
        const box = node.getBoundingClientRect()
        return box.left >= frame.left && box.right <= frame.right &&
          box.top >= frame.top && box.bottom <= frame.bottom
      })
    })).toBe(true)
  })
}
