import type { Page } from '@playwright/test'
import type { Agent, RunDetail, RunSummary } from '../src/types'

export const agents: Agent[] = [
  ['orchestrator', 'Orchestrator', 'Team lead', 'workflow'],
  ['code-builder', 'Code Builder', 'Full-stack engineer', 'code-xml'],
  ['code-reviewer', 'Code Reviewer', 'Quality reviewer', 'clipboard-check'],
  ['researcher', 'Researcher', 'Research analyst', 'search'],
  ['ui-designer', 'UI Designer', 'Product designer', 'panels-top-left'],
  ['exam-coach', 'Exam Coach', 'BCA tutor', 'graduation-cap'],
  ['game-dev', 'Game Dev', 'Game developer', 'gamepad-2'],
  ['adlens-analyst', 'AdLens Analyst', 'Ad creative analyst', 'chart-no-axes-combined'],
].map(([slug, name, role, icon], i) => ({
  id: i + 1, slug, name, role, icon, description: 'Backend profile for ' + name,
  model: 'groq', color: '#2563EB', enabled: true, sort_order: i,
}))

export const goal = 'Build a Django project'
const timestamp = '2026-01-20T13:15:12Z'
const summary: RunSummary = {
  id: 17, goal, status: 'done', created_at: timestamp, finished_at: timestamp,
}

function codeRun(): RunDetail {
  return {
    ...summary,
    final_result: 'Mock plan for: ' + goal + '\nNo external actions were taken.',
    tasks: agents.slice(0, 3).map((agent, i) => ({
      id: i + 67, agent, title: 'Task for ' + agent.name, instruction: 'Brief for ' + agent.name,
      output: 'Mock output from ' + agent.name, status: 'done', wave: i + 1, sort_order: i,
      started_at: timestamp, finished_at: timestamp,
    })),
    approvals: [{
      id: 53, run: 17, action: 'Accept the proposed plan', status: 'pending', created_at: timestamp,
    }],
  }
}

// One isolated completed run per browser context. List responses intentionally
// omit tasks and approvals, forcing the client to fetch the detail endpoint.
export async function mockBackend(page: Page) {
  const run = codeRun()
  const posts: { path: string; body: unknown }[] = []
  await page.route('**/api/**', route => {
    const req = route.request()
    const path = new URL(req.url()).pathname
    if (req.method() === 'GET') {
      if (path === '/api/auth/session/') return route.fulfill({ json: {
        authenticated: true, username: 'owner', csrfToken: 'test-session-token', is_owner: true,
      } })
      if (path === '/api/profile/') return route.fulfill({ json: {
        display_name: 'Owner', answers: {}, onboarding_completed: true, tour_completed: true,
      } })
      if (path === '/api/provider-connections/' || path === '/api/connectors/') {
        return route.fulfill({ json: [] })
      }
      if (path === '/api/agents/') return route.fulfill({ json: agents })
      if (path === '/api/runs/') return route.fulfill({ json: [summary] })
      if (path === '/api/runs/17/') return route.fulfill({ json: run })
    }
    if (req.method() === 'POST') {
      posts.push({ path, body: req.postDataJSON() })
      if (path === '/api/runs/') return route.fulfill({ status: 201, json: run })
      const match = path.match(/^\/api\/approvals\/53\/(approve|reject)\/$/)
      if (match) {
        const item = run.approvals[0]
        const status = match[1] === 'approve' ? 'approved' : 'rejected'
        if (item.status !== 'pending' && item.status !== status) {
          return route.fulfill({ status: 409, json: { detail: 'This decision is final.', status: item.status } })
        }
        item.status = status
        return route.fulfill({ json: item })
      }
    }
    return route.fulfill({ status: 404, json: { detail: 'No mock for ' + path } })
  })
  return posts
}

/** Advanced destinations live under the sidebar "More" toggle (beginner nav). */
export async function openAdvanced(page: Page, name: string) {
  const target = page.getByRole('button', { name, exact: true })
  if (!(await target.isVisible().catch(() => false))) {
    await page.getByRole('button', { name: 'More options', exact: true }).click()
  }
  await target.click()
}
