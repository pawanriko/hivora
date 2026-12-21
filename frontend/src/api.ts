import type { Agent, ApprovalItem, ManagedAgent, RunDetail, RunSummary, Session, Task } from './types'

export type Decision = 'approve' | 'reject'

export function normalizeApiUrl(value = ''): string {
  const base = value.trim().replace(/\/+$/, '')
  return base.endsWith('/api') ? base : base + '/api'
}

const base = normalizeApiUrl(import.meta.env?.VITE_API_URL)
export const sessionExpired = 'hivora:session-expired'
// Django rotates its CSRF secret on sign-in. Keep only the latest masked
// token in memory. Session cookies stay under browser control.
let csrfToken = ''

export class ApiError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

function errorMessage(status: number, data: unknown): string {
  if (status === 401) return 'Invalid username or password.'
  if (status === 403) return 'Your session is no longer valid. Sign in again.'
  if (data && typeof data === 'object') {
    if ('detail' in data && typeof data.detail === 'string') return data.detail
    for (const [field, errors] of Object.entries(data)) {
      if (!Array.isArray(errors) || typeof errors[0] !== 'string') continue
      return ['goal', 'non_field_errors'].includes(field) ? errors[0] : field + ' · ' + errors[0]
    }
  }
  return 'Hivora request failed (HTTP ' + status + ').'
}

const invalidData = 'Unexpected API response. Check VITE_API_URL and the Django server.'

async function request(
  path: string, signal?: AbortSignal, body?: object, method = body ? 'POST' : 'GET',
): Promise<unknown> {
  const url = base + path
  if (new URL(url, location.href).origin !== location.origin) {
    throw new ApiError(0, 'Set VITE_API_URL to /api on this site. Cross-origin sign-in is disabled.')
  }

  const headers: Record<string, string> = { Accept: 'application/json' }
  const token = csrfToken
  if (body) headers['Content-Type'] = 'application/json'
  if (method !== 'GET') {
    if (!token) throw new ApiError(403, 'Session unavailable. Reload this page and sign in.')
    headers['X-CSRFToken'] = token
  }

  const controller = new AbortController()
  const cancel = () => controller.abort()
  if (signal?.aborted) throw new DOMException('Request canceled', 'AbortError')
  signal?.addEventListener('abort', cancel, { once: true })
  const timeout = setTimeout(cancel, 30_000)
  try {
    const response = await fetch(url, {
      method,
      mode: 'same-origin',
      headers,
      body: body ? JSON.stringify(body) : undefined,
      credentials: 'same-origin',
      cache: 'no-store',
      redirect: 'error',
      signal: controller.signal,
    })
    if (response.status === 204 && method === 'DELETE') return
    if ((response.status === 401 || response.status === 403) &&
        !path.startsWith('/auth/') && token && token === csrfToken && !signal?.aborted) {
      csrfToken = ''
      window.dispatchEvent(new Event(sessionExpired))
    }
    const data: unknown = await response.json().catch(error => {
      if (error instanceof SyntaxError) return null
      throw error
    })
    if (!response.ok) throw new ApiError(response.status, errorMessage(response.status, data))
    if (data === null) throw new ApiError(response.status, invalidData)
    return data
  } catch (error) {
    if (signal?.aborted || error instanceof ApiError) throw error
    const reason = controller.signal.aborted ? 'The request timed out.' : 'Could not reach the Hivora API.'
    const advice = path === '/runs/' && method === 'POST'
      ? ' Check execution history before retrying.'
      : ' Check your connection and the server.'
    throw new ApiError(0, reason + advice)
  } finally {
    clearTimeout(timeout)
    signal?.removeEventListener('abort', cancel)
  }
}

// Check collection shapes at the boundary so a proxy page, DRF error or
// incompatible response cannot be rendered as a run.
function isRow(value: unknown): value is Record<string, unknown> {
  return !!value && typeof value === 'object' && 'id' in value && Number.isSafeInteger(value.id)
}

function strings(row: Record<string, unknown>, ...keys: string[]): boolean {
  return keys.every(key => typeof row[key] === 'string')
}

function timestamp(value: unknown): boolean {
  return value === null || typeof value === 'string'
}

function isAgent(value: unknown): value is Agent {
  return isRow(value) &&
    strings(value, 'name', 'slug', 'role', 'description', 'model', 'icon', 'color') &&
    typeof value.enabled === 'boolean' && Number.isSafeInteger(value.sort_order)
}

function isSummary(value: unknown): value is RunSummary {
  return isRow(value) && strings(value, 'goal', 'created_at') && timestamp(value.finished_at) &&
    typeof value.status === 'string' && ['queued', 'running', 'done', 'failed'].includes(value.status)
}

function isApproval(value: unknown): value is ApprovalItem {
  return isRow(value) && strings(value, 'action', 'created_at') && Number.isSafeInteger(value.run) &&
    typeof value.status === 'string' && ['pending', 'approved', 'rejected'].includes(value.status)
}

function isTask(value: unknown): value is Task {
  return isRow(value) && isAgent(value.agent) && strings(value, 'title', 'instruction', 'output') &&
    Number.isSafeInteger(value.wave) && Number.isSafeInteger(value.sort_order) &&
    timestamp(value.started_at) && timestamp(value.finished_at) &&
    typeof value.status === 'string' && ['pending', 'working', 'done', 'failed', 'skipped'].includes(value.status)
}

function detail(value: unknown): RunDetail {
  if (
    !isRow(value) || !isSummary(value) ||
    !Array.isArray(value.tasks) || !value.tasks.every(isTask) ||
    !Array.isArray(value.approvals) || !value.approvals.every(a => isApproval(a) && a.run === value.id) ||
    typeof value.final_result !== 'string'
  ) throw new ApiError(200, invalidData)
  return { ...value, tasks: value.tasks, approvals: value.approvals, final_result: value.final_result }
}

async function auth(path: string, signal?: AbortSignal, body?: object): Promise<Session> {
  const data = await request('/auth/' + path + '/', signal, body)
  if (!data || typeof data !== 'object' || !('authenticated' in data) ||
      !('username' in data) || !('csrfToken' in data) ||
      typeof data.csrfToken !== 'string' || !data.csrfToken.trim() ||
      (path === 'login' && !data.authenticated) || (path === 'logout' && data.authenticated)) {
    throw new ApiError(200, invalidData)
  }
  if (signal?.aborted) throw new DOMException('Request canceled', 'AbortError')
  if (data.authenticated === true && typeof data.username === 'string' && data.username) {
    csrfToken = data.csrfToken
    return { authenticated: true, username: data.username, csrfToken }
  }
  if (data.authenticated === false && data.username === null) {
    csrfToken = data.csrfToken
    return { authenticated: false, username: null, csrfToken }
  }
  throw new ApiError(200, invalidData)
}

function isManagedAgent(value: unknown): value is ManagedAgent {
  return isAgent(value) && 'system_prompt' in value && typeof value.system_prompt === 'string'
}

type AgentInput = Omit<ManagedAgent, 'id'>

export const api = {
  session: (signal?: AbortSignal) => auth('session', signal),
  login: (username: string, password: string, signal?: AbortSignal) =>
    auth('login', signal, { username, password }),
  logout: (signal?: AbortSignal) => auth('logout', signal, {}),
  async managedAgents(signal?: AbortSignal): Promise<ManagedAgent[]> {
    const data = await request('/agents/manage/', signal)
    if (!Array.isArray(data) || !data.every(isManagedAgent)) throw new ApiError(200, invalidData)
    return data
  },
  async createAgent(input: AgentInput, signal?: AbortSignal): Promise<ManagedAgent> {
    const data = await request('/agents/manage/', signal, input)
    if (!isManagedAgent(data) || data.slug !== input.slug) throw new ApiError(201, invalidData)
    return data
  },
  async updateAgent(
    slug: string, input: Partial<Omit<AgentInput, 'slug'>>, signal?: AbortSignal,
  ): Promise<ManagedAgent> {
    const data = await request('/agents/manage/' + encodeURIComponent(slug) + '/', signal, input, 'PATCH')
    if (!isManagedAgent(data) || data.slug !== slug) throw new ApiError(200, invalidData)
    return data
  },
  async deleteRun(id: number, signal?: AbortSignal): Promise<void> {
    const data = await request('/runs/' + id + '/', signal, undefined, 'DELETE')
    if (data !== undefined) throw new ApiError(200, invalidData)
  },
  async rerun(id: number, signal?: AbortSignal): Promise<RunDetail> {
    return detail(await request('/runs/' + id + '/rerun/', signal, {}))
  },
  async agents(signal?: AbortSignal): Promise<Agent[]> {
    const data = await request('/agents/', signal)
    if (!Array.isArray(data) || !data.every(isAgent)) throw new ApiError(200, invalidData)
    return data
  },
  async runs(signal?: AbortSignal, offset = 0, search = '', status = ''): Promise<RunSummary[]> {
    const params = new URLSearchParams()
    if (offset) params.set('offset', String(offset))
    if (search.trim()) params.set('search', search.trim())
    if (status) params.set('status', status)
    const data = await request('/runs/' + (params.size ? '?' + params : ''), signal)
    if (!Array.isArray(data) || !data.every(isSummary)) throw new ApiError(200, invalidData)
    return data
  },
  async run(id: number, signal?: AbortSignal): Promise<RunDetail> {
    const data = detail(await request('/runs/' + id + '/', signal))
    if (data.id !== id) throw new ApiError(200, invalidData)
    return data
  },
  async createRun(goal: string, signal?: AbortSignal): Promise<RunDetail> {
    return detail(await request('/runs/', signal, { goal }))
  },
  async decide(id: number, action: Decision, signal?: AbortSignal): Promise<ApprovalItem> {
    const data = await request('/approvals/' + id + '/' + action + '/', signal, {})
    if (!isApproval(data) || data.id !== id || data.status !== (action === 'approve' ? 'approved' : 'rejected')) {
      throw new ApiError(200, invalidData)
    }
    return data
  },
}
