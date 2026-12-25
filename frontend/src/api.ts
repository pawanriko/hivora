import type { AuditEntry, CrewTemplate, Connector, ConnectorInput, ProviderConnection, ProviderConnectionInput, ProviderTestResult, UserProfile, Automation, AutomationChatReply, AutomationInput, ProviderChoice, ProviderResult, RunLimits, Agent, ApprovalItem, ManagedAgent, RunDetail, RunSummary, Session, Task } from './types'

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
  /** Machine-readable backend code, e.g. 'provider_key_required'. */
  readonly code?: string

  constructor(status: number, message: string, code?: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
  }
}

/** True when an error means "connect a provider key first" (any spelling). */
export function isProviderKeyRequired(error: unknown): boolean {
  if (error instanceof ApiError &&
    (error.code === 'provider_key_required' || error.code === 'missing_key')) return true
  const text = error instanceof Error ? error.message : String(error ?? '')
  return /provider_key_required|missing_key/.test(text)
}

export const PROVIDER_KEY_REQUIRED_MESSAGE =
  'Add a free provider key to run this workflow. Hivora is free to use with ' +
  'your own OpenRouter, Groq or Gemini key — connect one in Connectors, then retry.'

function errorCode(data: unknown): string | undefined {
  if (!data || typeof data !== 'object') return undefined
  const row = data as Record<string, unknown>
  if (typeof row.code === 'string' && row.code) return row.code
  const nested = row.error
  if (nested && typeof nested === 'object' &&
    typeof (nested as Record<string, unknown>).code === 'string') {
    return (nested as Record<string, unknown>).code as string
  }
  return undefined
}

function errorMessage(status: number, data: unknown): string {
  if (status === 401) return 'Invalid username or password.'
  const code = errorCode(data)
  const nested = data && typeof data === 'object' && 'error' in data &&
    data.error && typeof data.error === 'object' &&
    typeof (data.error as Record<string, unknown>).message === 'string'
    ? (data.error as Record<string, unknown>).message as string : ''
  const detail = (data && typeof data === 'object' && 'detail' in data &&
    typeof data.detail === 'string' ? data.detail : '') || nested
  if (code === 'provider_key_required' || code === 'missing_key') {
    // Prefer the backend's human message; never surface bare code jargon.
    return detail && !/provider_key_required|missing_key/.test(detail)
      ? detail : PROVIDER_KEY_REQUIRED_MESSAGE
  }
  if (status === 403 && /csrf/i.test(detail)) {
    return 'Security token expired (CSRF). Reload the page and try again — your session may still be valid.'
  }
  if (status === 403 && !detail) return 'Your session is no longer valid. Sign in again.'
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
  path: string, signal?: AbortSignal, body?: object, method = body ? 'POST' : 'GET', download?: 'md' | 'json',
  timeoutMs = 30_000,
): Promise<unknown> {
  const url = base + path
  if (new URL(url, location.href).origin !== location.origin) {
    throw new ApiError(0, 'Set VITE_API_URL to /api on this site. Cross-origin sign-in is disabled.')
  }

  const headers: Record<string, string> = { Accept: download ? '*/*' : 'application/json' }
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
  const timeout = setTimeout(cancel, timeoutMs)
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
    if (download && response.ok) {
      const type = response.headers.get('content-type')?.split(';')[0]
      const expected = download === 'md' ? 'text/markdown' : 'application/json'
      if (type !== expected) throw new ApiError(200, invalidData)
      return await response.blob()
    }
    const data: unknown = await response.json().catch(error => {
      if (error instanceof SyntaxError) return null
      throw error
    })
    if (!response.ok) {
      const detail = data && typeof data === 'object' && 'detail' in data &&
        typeof data.detail === 'string' ? data.detail : ''
      const csrfFailure = /csrf/i.test(detail)
      const code = errorCode(data)
      // A missing provider key is not a dead session, even on HTTP 403.
      const keyRequired = code === 'provider_key_required' || code === 'missing_key'
      if ((response.status === 401 || response.status === 403) && !csrfFailure && !keyRequired &&
          !path.startsWith('/auth/') && token && token === csrfToken && !signal?.aborted) {
        csrfToken = ''
        window.dispatchEvent(new Event(sessionExpired))
      }
      throw new ApiError(response.status, errorMessage(response.status, data), code)
    }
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

function count(value: unknown): boolean {
  return value == null || (typeof value === 'number' && Number.isSafeInteger(value) && value >= 0)
}

function money(value: unknown): boolean {
  return value == null || (typeof value === 'string' && /^\d+(?:\.\d+)?$/.test(value))
}

function limits(row: Record<string, unknown>): boolean {
  return count(row.token_limit) && money(row.cost_limit_usd) && money(row.usd_per_million)
}

function usage(row: Record<string, unknown>): boolean {
  return money(row.estimated_cost_usd) && count(row.prompt_tokens) && count(row.completion_tokens) &&
    count(row.known_prompt_tokens) && count(row.known_completion_tokens) && count(row.usage_calls)
}

function isAuditEntry(entry: unknown): entry is AuditEntry {
  return isRow(entry) && strings(entry, 'event', 'created_at') &&
    !!entry.details && typeof entry.details === 'object' && !Array.isArray(entry.details)
}

function isSmokeResult(value: unknown): value is ProviderResult {
  if (!value || typeof value !== 'object') return false
  const row = value as Record<string, unknown>
  const error = row.error
  return typeof row.ok === 'boolean' && usage(row) &&
    (row.provider === null || typeof row.provider === 'string') &&
    (row.model === null || typeof row.model === 'string') &&
    (row.latency_ms === null || (typeof row.latency_ms === 'number' && row.latency_ms >= 0)) &&
    (row.ok ? error === null : !!error && typeof error === 'object' &&
      'message' in error && typeof error.message === 'string' &&
      'code' in error && typeof error.code === 'string' &&
      'http_status' in error && count(error.http_status))
}

function isSummary(value: unknown): value is RunSummary {
  return isRow(value) && usage(value) && limits(value) && strings(value, 'goal', 'created_at') && timestamp(value.finished_at) &&
    typeof value.status === 'string' && ['queued', 'running', 'paused', 'done', 'failed'].includes(value.status)
}

function isApproval(value: unknown): value is ApprovalItem {
  return isRow(value) && strings(value, 'action', 'created_at') && Number.isSafeInteger(value.run) &&
    (value.task_id == null || Number.isSafeInteger(value.task_id)) &&
    typeof value.status === 'string' && ['pending', 'approved', 'rejected'].includes(value.status)
}

function isTask(value: unknown): value is Task {
  const artifact = value && typeof value === 'object'
    ? (value as Record<string, unknown>).artifact : undefined
  return isRow(value) && usage(value) && isAgent(value.agent) && strings(value, 'title', 'instruction', 'output') &&
    (artifact === undefined || artifact === null ||
      (typeof artifact === 'object' && !Array.isArray(artifact) &&
        (artifact as Record<string, unknown>).kind === 'html' &&
        typeof (artifact as Record<string, unknown>).html === 'string')) &&
    (value.retryable === undefined || typeof value.retryable === 'boolean') &&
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

function recoveryCode(data: unknown): string {
  if (!data || typeof data !== 'object' || !('recovery_code' in data) ||
      typeof data.recovery_code !== 'string' || !data.recovery_code) {
    throw new ApiError(200, invalidData)
  }
  return data.recovery_code
}

async function auth(path: string, signal?: AbortSignal, body?: object): Promise<Session & { code?: string }> {
  const data = await request('/auth/' + path + '/', signal, body)
  if (!data || typeof data !== 'object' || !('authenticated' in data) ||
      !('username' in data) || !('csrfToken' in data) ||
      typeof data.csrfToken !== 'string' || !data.csrfToken.trim() ||
      ((path === 'login' || path === 'signup') && !data.authenticated) || (path === 'logout' && data.authenticated)) {
    throw new ApiError(200, invalidData)
  }
  if (signal?.aborted) throw new DOMException('Request canceled', 'AbortError')
  const oauthRaw = 'oauth' in data ? data.oauth : null
  const oauth = oauthRaw && typeof oauthRaw === 'object' &&
    typeof (oauthRaw as Record<string, unknown>).google === 'boolean' &&
    typeof (oauthRaw as Record<string, unknown>).github === 'boolean'
    ? oauthRaw as { google: boolean; github: boolean }
    : { google: false, github: false }
  const isOwner = 'is_owner' in data && data.is_owner === true
  const email = 'email' in data && typeof data.email === 'string' && data.email
    ? data.email : null
  const emailVerified = 'email_verified' in data && data.email_verified === true
  if (data.authenticated === true && typeof data.username === 'string' && data.username) {
    csrfToken = data.csrfToken
    return { authenticated: true, username: data.username, csrfToken, oauth, is_owner: isOwner,
      email, email_verified: emailVerified,
      code: path === 'signup' ? recoveryCode(data) : undefined }
  }
  if (data.authenticated === false && data.username === null) {
    csrfToken = data.csrfToken
    return { authenticated: false, username: null, csrfToken, oauth, is_owner: false,
      email: null, email_verified: false }
  }
  throw new ApiError(200, invalidData)
}

function isTemplate(value: unknown): value is CrewTemplate {
  if (!value || typeof value !== 'object') return false
  const crew = value as Record<string, unknown>
  return strings(crew, 'name', 'description', 'goal') &&
    typeof crew.slug === 'string' && /^[a-z0-9-]+$/.test(crew.slug) &&
    [crew.steps, crew.unavailable].every(entries =>
      Array.isArray(entries) && entries.every(entry => typeof entry === 'string'))
}

function isAutomation(value: unknown): value is Automation {
  return isRow(value) && limits(value) &&
    (value.approval_steps === undefined || (Array.isArray(value.approval_steps) &&
      value.approval_steps.every(step => typeof step === 'string'))) &&
    strings(value, 'name', 'goal', 'model', 'created_at', 'updated_at') &&
    Array.isArray(value.steps) && value.steps.every(step => typeof step === 'string') &&
    typeof value.trigger === 'string' &&
    ['manual', 'hourly', 'daily', 'weekly'].includes(value.trigger) &&
    typeof value.enabled === 'boolean' &&
    (value.run_time === null || value.run_time === undefined || typeof value.run_time === 'string') &&
    timestamp(value.next_run_at) && timestamp(value.last_run_at)
}

function isManagedAgent(value: unknown): value is ManagedAgent {
  return isAgent(value) && 'system_prompt' in value && typeof value.system_prompt === 'string'
}

type AgentInput = Omit<ManagedAgent, 'id'>

export const api = {
  async smoke(provider: ProviderChoice, signal?: AbortSignal): Promise<ProviderResult> {
    const data = await request('/providers/smoke/', signal, { provider }, 'POST', undefined, 60_000)
    if (!isSmokeResult(data)) throw new ApiError(200, invalidData)
    return data
  },
  async audit(offset: number, signal?: AbortSignal): Promise<AuditEntry[]> {
    const data = await request('/audit/?limit=50&offset=' + offset, signal)
    if (!Array.isArray(data) || !data.every(isAuditEntry)) throw new ApiError(200, invalidData)
    return data
  },
  async events(id: number, cursor: string, signal: AbortSignal) {
    const query = cursor ? '?cursor=' + encodeURIComponent(cursor) : ''
    const data = await request('/runs/' + id + '/events/' + query, signal)
    if (!data || typeof data !== 'object' || !('cursor' in data) ||
        typeof data.cursor !== 'string' || !data.cursor || !('run' in data)) {
      throw new ApiError(200, invalidData)
    }
    const run = data.run === null ? null : detail(data.run)
    if (run && run.id !== id) throw new ApiError(200, invalidData)
    return { run, cursor: data.cursor }
  },
  async exportRun(id: number, format: 'json' | 'md', signal: AbortSignal): Promise<Blob> {
    const data = await request('/runs/' + id + '/export/?format=' + format, signal, undefined, 'GET', format)
    if (!(data instanceof Blob) || data.size === 0) throw new ApiError(200, invalidData)
    return data
  },
  session: (signal?: AbortSignal) => auth('session', signal),
  login: (username: string, password: string, signal?: AbortSignal) =>
    auth('login', signal, { username, password }),
  recover: async (username: string, recovery_code: string, password: string, confirm: string) =>
    recoveryCode(await request('/auth/recover/', undefined, { username, recovery_code, password, confirm })),
  regenerate: async () => recoveryCode(await request('/auth/regenerate/', undefined, {})),
  signup: (username: string, password: string, email?: string, signal?: AbortSignal) =>
    auth('signup', signal, email ? { username, password, email } : { username, password }),
  async requestPasswordReset(identifier: string): Promise<string> {
    const data = await request('/auth/password-reset/request/', undefined, { identifier })
    if (!data || typeof data !== 'object' || !('detail' in data) ||
        typeof data.detail !== 'string') throw new ApiError(200, invalidData)
    return data.detail
  },
  async confirmPasswordReset(token: string, password: string): Promise<string> {
    const data = await request('/auth/password-reset/confirm/', undefined, { token, password })
    if (!data || typeof data !== 'object' || !('detail' in data) ||
        typeof data.detail !== 'string') throw new ApiError(200, invalidData)
    return data.detail
  },
  async verifyEmail(token: string): Promise<string> {
    const data = await request('/auth/email-verification/verify/', undefined, { token })
    if (!data || typeof data !== 'object' || !('detail' in data) ||
        typeof data.detail !== 'string') throw new ApiError(200, invalidData)
    return data.detail
  },
  async resendVerification(email?: string): Promise<{ detail: string; email_verified: boolean }> {
    const data = await request(
      '/auth/email-verification/resend/', undefined, email ? { email } : {},
    )
    if (!data || typeof data !== 'object' || !('detail' in data) ||
        typeof data.detail !== 'string') throw new ApiError(200, invalidData)
    return {
      detail: data.detail,
      email_verified: 'email_verified' in data && data.email_verified === true,
    }
  },
  logout: (signal?: AbortSignal) => auth('logout', signal, {}),
  async templates(signal?: AbortSignal): Promise<CrewTemplate[]> {
    const data = await request('/templates/', signal)
    if (!Array.isArray(data) || !data.every(isTemplate)) throw new ApiError(200, invalidData)
    return data
  },
  async cloneTemplate(slug: string, idempotencyKey: string): Promise<Automation> {
    const data = await request('/templates/' + encodeURIComponent(slug) + '/clone/', undefined, {
      idempotency_key: idempotencyKey,
    })
    if (!isAutomation(data)) throw new ApiError(201, invalidData)
    return data
  },
  async automations(signal?: AbortSignal): Promise<Automation[]> {
    const data = await request('/automations/', signal)
    if (!Array.isArray(data) || !data.every(isAutomation)) throw new ApiError(200, invalidData)
    return data
  },
  async createAutomation(input: AutomationInput): Promise<Automation> {
    const data = await request('/automations/', undefined, input)
    if (!isAutomation(data)) throw new ApiError(201, invalidData)
    return data
  },
  async updateAutomation(id: number, input: AutomationInput): Promise<Automation> {
    const data = await request('/automations/' + id + '/', undefined, input, 'PATCH')
    if (!isAutomation(data) || data.id !== id) throw new ApiError(200, invalidData)
    return data
  },
  async deleteAutomation(id: number): Promise<void> {
    const data = await request('/automations/' + id + '/', undefined, undefined, 'DELETE')
    if (data !== undefined) throw new ApiError(200, invalidData)
  },
  async runAutomation(id: number): Promise<RunDetail> {
    return detail(await request('/automations/' + id + '/run/', undefined, {}))
  },
  async webhook(id: number, method: 'GET' | 'POST' | 'DELETE', signal?: AbortSignal) {
    const data = await request('/automations/' + id + '/webhook/', signal,
      method === 'GET' ? undefined : {}, method)
    if (method === 'DELETE' && data === undefined) return null
    if (data && typeof data === 'object' && 'path' in data) {
      if (data.path === null && method === 'GET') return null
      if (typeof data.path === 'string' && /^\/api\/webhooks\/[a-f0-9-]{36}\/$/.test(data.path)) {
        const url = new URL(data.path, location.origin).href
        if (method === 'GET') return { url, token: '' }
        if (method === 'POST' && 'token' in data && typeof data.token === 'string' && data.token) {
          return { url, token: data.token }
        }
      }
    }
    throw new ApiError(200, invalidData)
  },
  async automationChat(message: string, automationId: number | null, idempotencyKey?: string): Promise<AutomationChatReply> {
    const body: Record<string, unknown> = automationId === null ? { message } : { message, automation_id: automationId }
    if (idempotencyKey && automationId === null) body.idempotency_key = idempotencyKey
    // Provider chain can take minutes; a 30s timeout caused duplicate creates on retry.
    const data = await request('/automation-chat/', undefined, body, 'POST', undefined, 150_000)
    if (!data || typeof data !== 'object') throw new ApiError(200, invalidData)
    const row = data as Record<string, unknown>
    if (typeof row.reply !== 'string' ||
      (row.mode !== 'provider' && row.mode !== 'local-parser') ||
      (row.provider !== null && typeof row.provider !== 'string') ||
      (row.model !== null && typeof row.model !== 'string') ||
      (row.action !== 'created' && row.action !== 'updated' && row.action !== 'clarify') ||
      !(row.automation === null || isAutomation(row.automation)) ||
      !Array.isArray(row.changes) || !row.changes.every(change => typeof change === 'string')) {
      throw new ApiError(200, invalidData)
    }
    // A direct Kai build reply carries the started run; validate it like
    // any run detail so the chat card can trust its status and artifact.
    const run = row.run === undefined || row.run === null ? null : detail(row.run)
    return { ...(row as unknown as AutomationChatReply), run }
  },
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
  async createRun(goal: string, signal?: AbortSignal, limits?: RunLimits): Promise<RunDetail> {
    return detail(await request('/runs/', signal, { goal, ...limits }))
  },
  async retryStep(runId: number, taskId: number, signal?: AbortSignal): Promise<RunDetail> {
    const run = detail(await request(`/runs/${runId}/tasks/${taskId}/retry/`, signal, {}))
    if (run.id !== runId) throw new ApiError(202, invalidData)
    return run
  },
  async decide(id: number, action: Decision, signal?: AbortSignal, instruction?: string): Promise<ApprovalItem> {
    const body = action === 'approve' && instruction ? { instruction } : {}
    const data = await request('/approvals/' + id + '/' + action + '/', signal, body)
    if (!isApproval(data) || data.id !== id || data.status !== (action === 'approve' ? 'approved' : 'rejected')) {
      throw new ApiError(200, invalidData)
    }
    return data
  },

  async profile(signal?: AbortSignal): Promise<UserProfile> {
    const data = await request('/profile/', signal)
    if (!data || typeof data !== 'object') throw new ApiError(200, invalidData)
    const row = data as Record<string, unknown>
    if (typeof row.display_name !== 'string' || typeof row.onboarding_completed !== 'boolean' ||
      typeof row.tour_completed !== 'boolean' || !row.answers || typeof row.answers !== 'object') {
      throw new ApiError(200, invalidData)
    }
    return row as unknown as UserProfile
  },
  async updateProfile(patch: Partial<UserProfile>): Promise<UserProfile> {
    const data = await request('/profile/', undefined, patch, 'PATCH')
    if (!data || typeof data !== 'object') throw new ApiError(200, invalidData)
    return data as UserProfile
  },
  async providerConnections(signal?: AbortSignal): Promise<ProviderConnection[]> {
    const data = await request('/provider-connections/', signal)
    if (!Array.isArray(data)) throw new ApiError(200, invalidData)
    return data as ProviderConnection[]
  },
  async saveProviderConnection(input: ProviderConnectionInput): Promise<ProviderConnection> {
    const data = await request('/provider-connections/', undefined, input)
    if (!isRow(data)) throw new ApiError(201, invalidData)
    return data as unknown as ProviderConnection
  },
  async updateProviderConnection(id: number, patch: Partial<ProviderConnectionInput>): Promise<ProviderConnection> {
    const data = await request('/provider-connections/' + id + '/', undefined, patch, 'PATCH')
    if (!isRow(data) || data.id !== id) throw new ApiError(200, invalidData)
    return data as unknown as ProviderConnection
  },
  async deleteProviderConnection(id: number): Promise<void> {
    await request('/provider-connections/' + id + '/', undefined, undefined, 'DELETE')
  },
  async connectors(signal?: AbortSignal): Promise<Connector[]> {
    const data = await request('/connectors/', signal)
    if (!Array.isArray(data)) throw new ApiError(200, invalidData)
    return data as Connector[]
  },
  async createConnector(input: ConnectorInput): Promise<Connector> {
    const data = await request('/connectors/', undefined, input)
    if (!isRow(data)) throw new ApiError(201, invalidData)
    return data as unknown as Connector
  },
  async updateConnector(id: number, patch: ConnectorInput): Promise<Connector> {
    const data = await request('/connectors/' + id + '/', undefined, patch, 'PATCH')
    if (!isRow(data) || data.id !== id) throw new ApiError(200, invalidData)
    return data as unknown as Connector
  },
  async deleteConnector(id: number): Promise<void> {
    await request('/connectors/' + id + '/', undefined, undefined, 'DELETE')
  },
  async testProviderConnection(id: number): Promise<ProviderTestResult> {
    const data = await request('/provider-connections/' + id + '/test/', undefined, {}, 'POST', undefined, 60_000)
    if (!data || typeof data !== 'object' || typeof (data as Record<string, unknown>).ok !== 'boolean') {
      throw new ApiError(200, invalidData)
    }
    return data as ProviderTestResult
  },
  async testConnector(id: number): Promise<Connector> {
    const data = await request('/connectors/' + id + '/test/', undefined, {}, 'POST', undefined, 60_000)
    if (!isRow(data) || data.id !== id) throw new ApiError(200, invalidData)
    return data as unknown as Connector
  },
}
