import { Skeleton } from './Skeleton'
import { useEffect, useState } from 'react'
import type { Agent, RunDetail, RunSummary, NodeInfo, NodeStatus, WorkspaceView } from './types'
import { LimitFields, type LimitDraft } from './RunLimits'
import { Icon } from './Icon'
import { tokenCount, tokenBreakdown, totalTokens } from './usage'
import './panels.css'

type SidebarProps = {
  agents: Agent[]
  loading: boolean
  statuses?: Record<string, NodeStatus>
  run: RunDetail | null
  limits: LimitDraft
  setLimits: (v: LimitDraft) => void
  goal: string
  setGoal: (v: string) => void
  selected: string
  onSelect: (id: string) => void
  collapsed: boolean
  onToggle: () => void
  view: WorkspaceView
  onView: (v: WorkspaceView) => void
  busy: boolean
}

type InspectorProps = {
  node: NodeInfo | null
  run: RunDetail | null
  collapsed: boolean
  onToggle: () => void
}

type HistoryProps = {
  runs: RunSummary[]
  loading: boolean
  onOpen: (id: number) => void
  onRefresh: () => void
  error: string | null
  hasMore: boolean
  onMore: () => void
  search: string
  onSearch: (value: string) => void
  status: string
  onStatus: (value: string) => void
  onRerun: (id: number) => void
  onDelete: (id: number) => Promise<boolean>
  busy: boolean
}

function Status({ value }: { value: string }) {
  return (
    <span className="hp-status" data-status={value}>
      <span aria-hidden="true" />{value.replace('-', ' ')}
    </span>
  )
}

function timestamp(date: string) {
  return new Date(date).toLocaleString(undefined, {
    month: 'short', day: 'numeric', year: 'numeric', hour: 'numeric', minute: '2-digit',
  })
}

export function History({
  runs, loading, onOpen, onRefresh, error, hasMore, onMore,
  search, onSearch, status, onStatus, onRerun, onDelete, busy,
}: HistoryProps) {
  const [deleteId, setDeleteId] = useState<number | null>(null)
  useEffect(() => {
    if (deleteId === null) return
    const close = (event: KeyboardEvent) => {
      if (event.key === 'Escape') { event.preventDefault(); setDeleteId(null) }
    }
    document.addEventListener('keydown', close)
    return () => document.removeEventListener('keydown', close)
  }, [deleteId])
  return (
    <section className="hp-history" aria-labelledby="history-title" aria-busy={loading}>
      <header>
        <h2 id="history-title">Executions</h2>
        <button type="button" onClick={onRefresh} disabled={loading}>
          <Icon name="refresh-cw" size={14} /> Refresh
        </button>
      </header>
      <div className="hp-filters">
        <label>Search executions
          <input type="search" value={search} maxLength={200} placeholder="Search goals…" onChange={e => onSearch(e.target.value)} />
        </label>
        <label>Status filter
          <select value={status} onChange={e => onStatus(e.target.value)}>
            <option value="">All statuses</option>
            {['queued', 'running', 'paused', 'done', 'failed'].map(item => <option key={item} value={item}>{item[0].toUpperCase() + item.slice(1)}</option>)}
          </select>
        </label>
      </div>
      {error && <p role="alert">{error}</p>}
      {loading && <Skeleton label="Loading executions" />}
      {!loading && !error && !runs.length && (
        <p>Run a workflow to see its history here.</p>
      )}
      {runs.length > 0 && (
        <div className="hp-runs">
          {runs.map(run => (
            <div className="hp-run-entry" key={run.id}>
              <button className="hp-run" type="button" aria-label={`Open run ${run.id}`}
                onClick={() => onOpen(run.id)} disabled={busy || loading}>
                <span>#{run.id}</span>
                <strong title={run.goal}>{run.goal}</strong>
                <Status value={run.status} />
                <time dateTime={run.created_at}>{timestamp(run.created_at)}</time>
                <Icon name="chevron-right" size={15} />
              </button>
              <div className="hp-run-actions">
                <span className="hp-run-usage">Total tokens {totalTokens(run)} · {tokenBreakdown(run)}</span>
                <button type="button" aria-label={`Rerun ${run.id}`} disabled={busy} onClick={() => onRerun(run.id)}>
                  <Icon name="refresh-cw" size={14} /> Rerun
                </button>
                {deleteId === run.id ? <>
                  <button type="button" className="hp-danger" disabled={busy} onClick={async () => {
                    if (await onDelete(run.id)) setDeleteId(null)
                  }}>Confirm delete</button>
                  <button type="button" onClick={() => setDeleteId(null)}>Cancel</button>
                </> : <button type="button" className="hp-danger" aria-label={`Delete ${run.id}`}
                  disabled={busy || ['queued', 'running', 'paused'].includes(run.status)}
                  onClick={() => setDeleteId(run.id)}>Delete</button>}
              </div>
            </div>
          ))}
        </div>
      )}
      {hasMore && <button className="hp-more" type="button" onClick={onMore} disabled={loading}>Load more</button>}
    </section>
  )
}

const presets = [
  ['Build API', 'Build a Django API for a habit tracker and review the code.'],
  ['BCA exam', 'Prepare short DBMS revision notes and practice questions for my BCA exam.'],
  ['AdLens', 'Analyze an ad creative with AdLens and suggest one experiment.'],
]

function PanelToggle({ side, collapsed, onToggle }: {
  side: 'left' | 'right'
  collapsed: boolean
  onToggle: () => void
}) {
  const label = (collapsed ? 'Expand ' : 'Collapse ') + (side === 'left' ? 'sidebar' : 'inspector')
  return (
    <button
      type="button"
      className="hp-toggle"
      title={label}
      aria-label={label}
      aria-expanded={!collapsed}
      onClick={onToggle}
    >
      <Icon name={`panel-${side}`} size={17} />
    </button>
  )
}

// Beginner-first: everyday actions up top, power tools under "More".
const destinations = [
  ['chat', 'Chat', 'message-circle', 'Ask anything, or describe a task in plain words'],
  ['templates', 'Templates', 'layers', 'Ready-made automations — pick one and go'],
  ['automations', 'Automations', 'zap', 'Tasks that run by themselves, on a schedule'],
  ['workflow', 'Workflow', 'workflow', 'Give a goal and watch AI helpers work on it'],
] as const
const advancedDestinations = [
  ['executions', 'Executions', 'history', 'History of past runs'],
  ['agents', 'Agents', 'layers', 'Your AI helpers catalogue'],
  ['providers', 'Providers', 'activity', 'AI models and usage'],
  ['connectors', 'Connectors', 'network', 'Settings, API keys and connected tools'],
  ['audit', 'Audit', 'list-checks', 'Your activity log'],
] as const

export function Sidebar({
  agents, loading, statuses, run, goal, setGoal, limits, setLimits, selected, onSelect, collapsed, onToggle, view, onView, busy,
}: SidebarProps) {
  const goalLength = Array.from(goal.trim()).length
  const [showAdvanced, setShowAdvanced] = useState(() =>
    advancedDestinations.some(([page]) => page === view))
  return (
    <aside className="hp-sidebar" aria-label="Workflow sidebar" data-collapsed={collapsed}>
      <header className="hp-heading">
        <h2>Workspace</h2>
        <PanelToggle side="left" collapsed={collapsed} onToggle={onToggle} />
      </header>
      <nav aria-label="Workspace">
        {destinations.map(([page, label, icon, hint]) => (
          <button type="button" key={page} title={hint} aria-label={label}
            aria-current={page === view ? 'page' : undefined} onClick={() => onView(page)}>
            <Icon name={icon} size={16} /><span>{label}</span>
          </button>
        ))}
        <button type="button" className="hp-more" aria-expanded={showAdvanced}
          aria-label="More options" title="History, AI helpers, settings and keys"
          onClick={() => setShowAdvanced(v => !v)}>
          <Icon name="list-checks" size={16} /><span>More</span>
          <span aria-hidden="true">{showAdvanced ? '▾' : '▸'}</span>
        </button>
        {showAdvanced && advancedDestinations.map(([page, label, icon, hint]) => (
          <button type="button" key={page} className="hp-advanced" title={hint} aria-label={label}
            aria-current={page === view ? 'page' : undefined} onClick={() => onView(page)}>
            <Icon name={icon} size={16} /><span>{label}</span>
          </button>
        ))}
      </nav>
      {!collapsed && view === 'workflow' && (
        <div className="hp-goal">
          <label htmlFor="workflow-goal">
            Goal
            {goalLength > 3500 && <span>{goalLength} / 4000</span>}
          </label>
          <textarea
            id="workflow-goal"
            placeholder="What should your agents do?"
            value={goal}
            disabled={busy}
            aria-invalid={goalLength > 4000}
            rows={3}
            onChange={event => setGoal(event.target.value)}
          />
          <div className="hp-presets">
            {presets.map(([label, text]) => (
              <button
                type="button"
                key={label}
                title={text}
                disabled={busy}
                onClick={() => setGoal(text)}
              >
                {label}
              </button>
            ))}
          </div>
          <LimitFields value={limits} onChange={setLimits} disabled={busy} />
        </div>
      )}
      {view === 'workflow' && (
        <section className="hp-agents" aria-label="Agents">
          {!collapsed && <h3>Agents <span>{agents.length}</span></h3>}
          <div>
            {loading ? <Skeleton label="Loading specialists" /> : agents.map(agent => {
              const task = run?.tasks.find(task => task.agent.slug === agent.slug)
              const state = statuses?.[agent.slug] ?? task?.status ?? (run ? 'not-selected' : 'idle')
              const text = state.replace('-', ' ')
              return (
                <button
                  type="button"
                  key={agent.slug}
                  aria-pressed={selected === agent.slug}
                  title={`${agent.name} · ${text}`}
                  aria-label={`${agent.name}, ${text}`}
                  onClick={() => onSelect(agent.slug)}
                >
                  <Icon name={agent.icon} size={16} style={{ color: 'color-mix(in srgb, ' + agent.color + ' 32%, var(--muted))' }} />
                  {!collapsed && <span className="hp-name">{agent.name}</span>}
                  <span className="hp-dot" data-status={state} aria-hidden="true" />
                </button>
              )
            })}
          </div>
        </section>
      )}
    </aside>
  )
}

function Parameters({ node, run }: Pick<InspectorProps, 'run'> & { node: NodeInfo }) {
  const { agent, task } = node
  const usage = node.kind === 'final' ? run : task
  return (
    <>
      {agent && <p className="hp-description">{agent.description}</p>}
      <dl className="hp-fields">
        <dt>Status</dt><dd><Status value={node.status} /></dd>
        {agent && <><dt>Model</dt><dd>{agent.model}</dd></>}
        {run && <><dt>Run</dt><dd>#{run.id}</dd></>}
        {task && <><dt>Wave</dt><dd>{task.wave}</dd></>}
        {usage && <>
          <dt>Prompt tokens</dt><dd>{tokenCount(usage.prompt_tokens)}</dd>
          <dt>Completion tokens</dt><dd>{tokenCount(usage.completion_tokens)}</dd>
          <dt>Total tokens</dt><dd>{totalTokens(usage)}</dd>
        </>}
        {node.kind === 'final' && run && (
          <>
            <dt>Tasks</dt><dd>{run.tasks.length}</dd>
            <dt>Approvals</dt><dd>{run.approvals.length}</dd>
          </>
        )}
      </dl>
      {task && (
        <div className="hp-assignment">
          <h3>Task</h3>
          <strong>{task.title}</strong>
          <p>{task.instruction}</p>
        </div>
      )}
      {node.kind === 'goal' && (
        <div className="hp-assignment">
          <h3>Goal</h3>
          <p>{run?.goal || 'Enter a goal in the sidebar to start a workflow.'}</p>
        </div>
      )}
    </>
  )
}

function Output({ node, run }: Pick<InspectorProps, 'run'> & { node: NodeInfo }) {
  const [copyState, setCopyState] = useState('Copy')
  if (!run || node.status === 'idle' || node.status === 'working' || node.status === 'not-selected') {
    return <p className="hp-description">{node.status === 'not-selected'
      ? 'This agent was not assigned to this run.'
      : 'No output yet.'}</p>
  }

  const output = node.kind === 'goal'
    ? { goal: run.goal }
    : node.kind === 'final'
      ? { final_result: run.final_result, approvals: run.approvals, prompt_tokens: run.prompt_tokens, completion_tokens: run.completion_tokens }
      : node.task
  if (!output) return <p className="hp-description">No output yet.</p>
  const json = JSON.stringify(output, null, 2)

  async function copy() {
    try {
      await navigator.clipboard.writeText(json)
      setCopyState('Copied')
    } catch {
      setCopyState('Select text to copy')
    }
  }

  return (
    <div className="hp-output">
      <button type="button" onClick={copy} aria-live="polite">
        <Icon name="copy" size={13} /> {copyState}
      </button>
      <pre>{json}</pre>
    </div>
  )
}

export function Inspector({ node, run, collapsed, onToggle }: InspectorProps) {
  const [showOutput, setShowOutput] = useState(false)
  return (
    <aside className="hp-inspector" aria-label="Node inspector" data-collapsed={collapsed}>
      <header className="hp-heading">
        <h2>Inspector</h2>
        <PanelToggle side="right" collapsed={collapsed} onToggle={onToggle} />
      </header>
      {!collapsed && (node ? (
        <>
          <div className="hp-node">
            <Icon name={node.icon} size={21} style={{ color: 'var(--accent)' }} />
            <div><strong>{node.title}</strong><span>{node.role}</span></div>
          </div>
          <div className="hp-tabs" role="group" aria-label="Inspector view">
            <button type="button" aria-pressed={!showOutput} onClick={() => setShowOutput(false)}>
              Parameters
            </button>
            <button type="button" aria-pressed={showOutput} onClick={() => setShowOutput(true)}>
              Output <span>JSON</span>
            </button>
          </div>
          {showOutput
            ? <Output key={`${node.id}-${run?.id}`} node={node} run={run} />
            : <Parameters node={node} run={run} />}
        </>
      ) : <p className="hp-description">Select a node to inspect its parameters and output.</p>)}
    </aside>
  )
}
