import type { Agent, NodeInfo, NodeStatus, RunDetail, Task } from './types'

const definitions = [
  ['orchestrator', 'Orchestrator', 'Team lead', 'workflow'],
  ['code-builder', 'Code Builder', 'Full-stack engineer', 'code-xml'],
  ['code-reviewer', 'Code Reviewer', 'Quality reviewer', 'clipboard-check'],
  ['researcher', 'Researcher', 'Research analyst', 'search'],
  ['ui-designer', 'UI Designer', 'Product designer', 'panels-top-left'],
  ['exam-coach', 'Exam Coach', 'BCA tutor', 'graduation-cap'],
  ['game-dev', 'Game Dev', 'Game developer', 'gamepad-2'],
  ['adlens-analyst', 'AdLens Analyst', 'Ad creative analyst', 'chart-no-axes-combined'],
] as const

// A read-only catalogue keeps the graph legible while the API is connecting.
export const DEFAULT_AGENTS: Agent[] = definitions.map(([slug, name, role, icon], sort_order) => ({
  id: 0, slug, name, role, icon, sort_order, description: '', model: 'groq',
  color: '#5e9188', enabled: true,
}))

export function taskStatus(task: Task | undefined, run: RunDetail | null, step: number | null): NodeStatus {
  if (!run) return 'idle'
  if (!task || task.status === 'skipped') return 'not-selected'
  if (step !== null) {
    if (task.wave > step) return 'idle'
    if (task.wave === step) return 'working'
    return task.status === 'failed' ? 'failed' : 'done'
  }
  if (task.status === 'working' || task.status === 'done' || task.status === 'failed') return task.status
  return 'idle'
}

export function getNode(id: string, agents: Agent[], run: RunDetail | null, step: number | null): NodeInfo | null {
  if (id === 'goal') return { id, title: 'Goal trigger', role: 'Workflow input', icon: 'zap', kind: 'goal', status: run ? 'done' : 'idle' }
  if (id === 'final') return { id, title: 'Final result', role: 'Output', icon: 'flag', kind: 'final', status: run ? (step !== null ? 'idle' : run.status === 'failed' ? 'failed' : run.status === 'done' ? 'done' : 'idle') : 'idle' }
  const agent = agents.find(a => a.slug === id)
  if (!agent) return null
  const task = run?.tasks.find(t => t.agent.slug === id)
  return { id, title: agent.name, role: agent.role, icon: agent.icon, kind: 'agent', agent, task, status: taskStatus(task, run, step) }
}

export function getStatuses(agents: Agent[], run: RunDetail | null, step: number | null): Record<string, NodeStatus> {
  return Object.fromEntries(agents.map(a => [a.slug, getNode(a.slug, agents, run, step)?.status ?? 'idle']))
}

const steps: Record<string, string> = {
  goal: 'Receive the goal', orchestrator: 'Route the goal', 'code-builder': 'Plan implementation',
  'code-reviewer': 'Verify evidence', researcher: 'Research sources', 'ui-designer': 'Outline interface',
  'exam-coach': 'Plan revision', 'game-dev': 'Scope gameplay', 'adlens-analyst': 'Analyze creative',
  final: 'Combine results',
}

export function nodeStep(node: NodeInfo): string {
  return node.task?.title || (Object.hasOwn(steps, node.id) ? steps[node.id] : 'Prepare assignment')
}
