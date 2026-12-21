export type RunStatus = 'queued' | 'running' | 'done' | 'failed'
export type TaskStatus = 'pending' | 'working' | 'done' | 'failed' | 'skipped'
export type ApprovalStatus = 'pending' | 'approved' | 'rejected'
export type NodeStatus = 'idle' | 'working' | 'done' | 'not-selected' | 'failed'
export interface Agent {
  id: number; name: string; slug: string; role: string; description: string
  model: string; icon: string; color: string; enabled: boolean; sort_order: number
}
export interface Task extends Usage {
  id: number; agent: Agent; title: string; instruction: string; status: TaskStatus
  output: string; wave: number; sort_order: number; started_at: string | null; finished_at: string | null
}
export interface ApprovalItem {
  id: number; run: number; action: string; status: ApprovalStatus; created_at: string
}
export interface RunSummary extends Usage {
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
export type Session = { csrfToken: string; oauth: OAuthStatus } & (
  | { authenticated: true; username: string }
  | { authenticated: false; username: null }
)

export type WorkspaceView = 'workflow' | 'chat' | 'automations' | 'executions' | 'agents' | 'providers' | 'audit'
export interface Usage {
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

export type AutomationTrigger = 'manual' | 'hourly' | 'daily' | 'weekly'
export interface Automation {
  id: number; name: string; goal: string; steps: string[]; model: string
  trigger: AutomationTrigger; enabled: boolean
  next_run_at: string | null; last_run_at: string | null
  created_at: string; updated_at: string
}
export type AutomationInput = Pick<Automation, 'name' | 'goal' | 'steps' | 'model' | 'trigger' | 'enabled'>

export interface AutomationChatReply {
  reply: string
  mode: 'provider' | 'local-parser'
  provider: string | null
  model: string | null
  action: 'created' | 'updated' | 'clarify'
  automation: Automation | null
  changes: string[]
}
