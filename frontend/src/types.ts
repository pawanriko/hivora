export type RunStatus = 'queued' | 'running' | 'paused' | 'done' | 'failed'
export type TaskStatus = 'pending' | 'working' | 'done' | 'failed' | 'skipped'
export type ApprovalStatus = 'pending' | 'approved' | 'rejected'
export type NodeStatus = 'idle' | 'working' | 'done' | 'not-selected' | 'failed'
export interface Agent {
  id: number; name: string; slug: string; role: string; description: string
  model: string; icon: string; color: string; enabled: boolean; sort_order: number
}
export interface TaskArtifact {
  kind: 'html'
  html: string
}
export interface Task extends Usage {
  retryable?: boolean
  /** Generated artifact (Kai Builder HTML); render only sandboxed. */
  artifact?: TaskArtifact | null
  id: number; agent: Agent; title: string; instruction: string; status: TaskStatus
  output: string; wave: number; sort_order: number; started_at: string | null; finished_at: string | null
}
export interface ApprovalItem {
  task_id?: number | null
  id: number; run: number; action: string; status: ApprovalStatus; created_at: string
}
export interface RunLimits {
  token_limit?: number | null
  cost_limit_usd?: string | null
  usd_per_million?: string
}
export interface RunSummary extends Usage, RunLimits {
  id: number; goal: string; status: RunStatus; created_at: string; finished_at: string | null
}
export interface RunDetail extends RunSummary {
  final_result: string; tasks: Task[]; approvals: ApprovalItem[]
}
export interface NodeInfo {
  id: string; title: string; role: string; icon: string; status: NodeStatus
  kind: 'goal' | 'agent' | 'final'; agent?: Agent; task?: Task
}

export interface ManagedAgent extends Agent {
  system_prompt: string
}

export interface OAuthStatus { google: boolean; github: boolean }
export type Session = {
  csrfToken: string; oauth: OAuthStatus; is_owner: boolean
  email: string | null; email_verified: boolean
} & (
  | { authenticated: true; username: string }
  | { authenticated: false; username: null }
)

export type WorkspaceView = 'workflow' | 'chat' | 'templates' | 'automations' | 'executions' | 'agents' | 'providers' | 'connectors' | 'audit'
export interface Usage {
  estimated_cost_usd?: string | null
  prompt_tokens?: number | null
  completion_tokens?: number | null
  known_prompt_tokens?: number | null
  known_completion_tokens?: number | null
  usage_calls?: number
}
export type ProviderChoice = 'auto' | 'groq' | 'gemini' | 'openrouter'
export interface ProviderResult extends Usage {
  ok: boolean
  provider: string | null
  model: string | null
  latency_ms: number | null
  error: { code: string; message: string; http_status: number | null } | null
}
export interface AuditEntry {
  id: number
  event: string
  created_at: string
  details: Record<string, unknown>
}

export interface CrewTemplate {
  slug: string
  name: string
  description: string
  goal: string
  steps: string[]
  unavailable: string[]
}

export type AutomationTrigger = 'manual' | 'hourly' | 'daily' | 'weekly'
export interface Automation extends RunLimits {
  approval_steps?: string[]
  id: number; name: string; goal: string; steps: string[]; model: string
  trigger: AutomationTrigger; enabled: boolean; run_time: string | null
  next_run_at: string | null; last_run_at: string | null
  created_at: string; updated_at: string
}
export type AutomationInput = RunLimits & Pick<Automation, 'approval_steps' | 'name' | 'goal' | 'steps' | 'model' | 'trigger' | 'enabled' | 'run_time'>

export interface AutomationChatReply {
  reply: string
  mode: 'provider' | 'local-parser'
  provider: string | null
  model: string | null
  action: 'created' | 'updated' | 'clarify'
  /** 'run' = a direct Kai Builder build started from chat. */
  kind?: 'answer' | 'automation' | 'run'
  code?: string
  automation: Automation | null
  /** Present when kind is 'run': the started workflow run. */
  run?: RunDetail | null
  changes: string[]
}

export interface UserProfile {
  display_name: string
  answers: Record<string, string | string[]>
  onboarding_completed: boolean
  tour_completed: boolean
}
export type ProviderKind = 'openrouter' | 'gemini' | 'groq' | 'custom' | 'codex' | 'chatgpt' | 'cursor' | 'claude'
export interface ProviderConnection {
  id: number; kind: ProviderKind; name: string; base_url: string; model: string
  enabled: boolean; has_key: boolean; key_hint: string
  key_unreadable?: boolean; stored_only?: boolean
  created_at: string; updated_at: string
}
export interface ProviderConnectionInput {
  kind: ProviderKind; name?: string; base_url?: string; model?: string
  api_key?: string; enabled?: boolean
}
export interface ProviderTestResult extends ProviderResult { stored_only?: boolean }
export interface Connector {
  id: number; kind: 'mcp' | 'plugin'; name: string; description: string
  transport: 'http' | 'stdio'; url: string; command: string; args: string[]
  enabled: boolean; status: 'untested' | 'ok' | 'error' | 'stored'
  tools_count: number | null; last_error: string; last_checked_at: string | null
  created_at: string; updated_at: string
}
export interface ConnectorInput {
  kind?: 'mcp' | 'plugin'; name?: string; description?: string
  transport?: 'http' | 'stdio'; url?: string; command?: string; args?: string[]
  enabled?: boolean
}
