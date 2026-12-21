export type RunStatus = 'queued' | 'running' | 'done' | 'failed'
export type TaskStatus = 'pending' | 'working' | 'done' | 'failed' | 'skipped'
export type ApprovalStatus = 'pending' | 'approved' | 'rejected'
export type NodeStatus = 'idle' | 'working' | 'done' | 'not-selected' | 'failed'
export interface Agent {
  id: number; name: string; slug: string; role: string; description: string
  model: string; icon: string; color: string; enabled: boolean; sort_order: number
}
export interface Task {
  id: number; agent: Agent; title: string; instruction: string; status: TaskStatus
  output: string; wave: number; sort_order: number; started_at: string | null; finished_at: string | null
}
export interface ApprovalItem {
  id: number; run: number; action: string; status: ApprovalStatus; created_at: string
}
export interface RunSummary {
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

export type Session = { csrfToken: string } & (
  | { authenticated: true; username: string }
  | { authenticated: false; username: null }
)
