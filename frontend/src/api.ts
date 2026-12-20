import type { Agent, ApprovalItem, RunDetail, RunSummary, Task } from './types'

export type Decision = 'approve' | 'reject'

export function normalizeApiUrl(value = ''): string {
  const base = value.trim().replace(/\/+$/, '')
  return base.endsWith('/api') ? base : base + '/api'
}

const base = normalizeApiUrl(import.meta.env?.VITE_API_URL)

export class ApiError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

function errorMessage(status: number, data: unknown): string {
  if (status === 401 || status === 403) {
    return 'Access denied. For a hosted server, sign in to Django admin on this site and retry.'
  }
  if (data && typeof data === 'object') {
    if ('detail' in data && typeof data.detail === 'string') return data.detail
    if ('goal' in data && Array.isArray(data.goal) && typeof data.goal[0] === 'string') {
      return data.goal[0]
    }
  }
  return 'Hivora request failed (HTTP ' + status + ').'
}

const invalidData = 'Unexpected API response. Check VITE_API_URL and the Django server.'

async function request(path: string, signal?: AbortSignal, body?: object): Promise<unknown> {
  const url = base + path
  const headers: Record<string, string> = { Accept: 'application/json' }
  if (body) {
    headers['Content-Type'] = 'application/json'
    // Never send an admin CSRF token to a cross-origin demo server.
    if (typeof document !== 'undefined' && new URL(url, location.href).origin === location.origin) {
      const token = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/)?.[1]
      if (token) headers['X-CSRFToken'] = token
    }
  }

  const controller = new AbortController()
  const cancel = () => controller.abort()
  if (signal?.aborted) throw new DOMException('Request canceled', 'AbortError')
  signal?.addEventListener('abort', cancel, { once: true })
  const timeout = setTimeout(cancel, 30_000)
  try {
    const response = await fetch(url, {
      method: body ? 'POST' : 'GET',
      headers,
      body: body ? JSON.stringify(body) : undefined,
      credentials: 'same-origin',
      cache: 'no-store',
      redirect: 'error',
      signal: controller.signal,
    })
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
    throw new ApiError(0, reason + (body ? ' Check execution history before retrying.' : ' Check your connection and the server.'))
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

export const api = {
  async agents(signal?: AbortSignal): Promise<Agent[]> {
    const data = await request('/agents/', signal)
    if (!Array.isArray(data) || !data.every(isAgent)) throw new ApiError(200, invalidData)
    return data
  },
  async runs(signal?: AbortSignal, offset = 0): Promise<RunSummary[]> {
    const data = await request('/runs/' + (offset ? '?offset=' + offset : ''), signal)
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
