import { useEffect, useRef, useState } from 'react'
import { BrandMark, Icon } from './Icon'
import { Canvas } from './Canvas'
import { History, Inspector, Sidebar } from './Panels'
import { DEFAULT_AGENTS, getNode, getStatuses } from './graph'
import { useWorkflow } from './useWorkflow'
import type { RunDetail } from './types'
import './app.css'

const themes = [
  { name: 'Dark', swatches: ['#14191e', '#293239', '#7ac9b1'] },
  { name: 'Light', swatches: ['#f5f7f7', '#dce5e4', '#167e69'] },
  { name: 'Purple', swatches: ['#1c1829', '#332b43', '#b8a2e6'] },
  { name: 'Ocean', swatches: ['#12232c', '#253d49', '#76c4d9'] },
  { name: 'Sunset', swatches: ['#261b1b', '#42302b', '#e4ab83'] },
] as const
type Theme = typeof themes[number]['name']
const prefix = 'hivora.workspace.'
function readSetting(key: string): string | null {
  try { return localStorage.getItem(prefix + key) } catch { return null }
}
function saveSetting(key: string, value: string) {
  try { localStorage.setItem(prefix + key, value) } catch { /* Storage is optional. */ }
}
function initialTheme(): Theme {
  const value = readSetting('theme')
  return themes.find(theme => theme.name === value)?.name ?? 'Dark'
}

function ThemePicker({ theme, setTheme }: { theme: Theme; setTheme: (theme: Theme) => void }) {
  const [open, setOpen] = useState(false)
  const wrapper = useRef<HTMLDivElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    if (!open) return
    function outside(event: PointerEvent) {
      if (!wrapper.current?.contains(event.target as Node)) setOpen(false)
    }
    function key(event: KeyboardEvent) {
      if (event.key === 'Escape') { setOpen(false); trigger.current?.focus() }
    }
    document.addEventListener('pointerdown', outside)
    document.addEventListener('keydown', key)
    return () => {
      document.removeEventListener('pointerdown', outside)
      document.removeEventListener('keydown', key)
    }
  }, [open])
  return <div className="theme-picker" ref={wrapper}>
    <button type="button" className="header-button" aria-label="Change theme" aria-expanded={open}
      aria-controls="theme-menu" ref={trigger} onClick={() => setOpen(v => !v)}>
      <Icon name="palette" size={17} /><span>Theme</span><Icon name="chevron-down" size={14} />
    </button>
    {open && <div className="theme-menu" id="theme-menu" role="group" aria-label="Themes">
      <div className="menu-caption">Appearance</div>
      {themes.map(option => <button key={option.name} type="button" aria-pressed={theme === option.name}
        onClick={() => { setTheme(option.name); setOpen(false); trigger.current?.focus() }}>
        <span className="swatches" aria-hidden="true">{option.swatches.map(color => <i key={color} style={{ background: color }} />)}</span>
        <span>{option.name}</span>{theme === option.name && <Icon name="check" size={16} />}
      </button>)}
    </div>}
  </div>
}

function duration(run: RunDetail | null) {
  if (!run?.finished_at) return '—'
  const ms = Math.max(0, Date.parse(run.finished_at) - Date.parse(run.created_at))
  if (!Number.isFinite(ms)) return '—'
  return ms < 1000 ? '<1 s' : `${(ms / 1000).toFixed(1)} s`
}
function report(run: RunDetail) {
  return [
    `# Hivora run #${run.id}`, '', '## Goal', run.goal, '', '## Result', run.final_result,
    '', '## Tasks', ...run.tasks.map(t => `- Wave ${t.wave} · ${t.agent.name}: ${t.title} (${t.status})\n  ${t.output.replaceAll('\n', '\n  ')}`),
    '', '## Approvals', ...run.approvals.map(a => `- [${a.status}] ${a.action}`),
  ].join('\n') + '\n'
}

function RunSummary({ run, step, busy, onDecide }: {
  run: RunDetail | null; step: number | null; busy: boolean
  onDecide: (id: number, action: 'approve' | 'reject') => Promise<void>
}) {
  const [expanded, setExpanded] = useState(true)
  const [notice, setNotice] = useState('')
  useEffect(() => {
    if (!notice) return
    const timer = setTimeout(() => setNotice(''), 3500)
    return () => clearTimeout(timer)
  }, [notice])
  const total = run?.tasks.length ?? 0
  const done = run?.tasks.filter(t => step === null ? ['done', 'failed', 'skipped'].includes(t.status) : t.wave < step).length ?? 0
  const progress = total ? Math.round(100 * done / total) : 0
  const state = step !== null ? 'Replaying' : run ? run.status[0].toUpperCase() + run.status.slice(1) : 'Ready'
  async function copy() {
    if (!run) return
    try { await navigator.clipboard.writeText(report(run)); setNotice('Report copied') }
    catch { setNotice('Clipboard unavailable. Use Download report.') }
  }
  function download() {
    if (!run) return
    const url = URL.createObjectURL(new Blob([report(run)], { type: 'text/markdown;charset=utf-8' }))
    const link = document.createElement('a')
    link.href = url; link.download = `hivora-run-${run.id}.md`; link.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  }
  return <section className="run-summary" aria-label="Run summary">
    <div className="summary-heading">
      <div className="summary-title"><Icon name="activity" size={17} /><h2>Run summary</h2>
        {run && <span className="run-id">#{run.id}</span>}
      </div>
      {run && <button className="summary-toggle" type="button" aria-expanded={expanded} onClick={() => setExpanded(v => !v)}>
        {expanded ? 'Hide result' : 'Result & approvals'}<Icon name={expanded ? 'chevron-down' : 'chevron-right'} size={15} />
      </button>}
      {!run && <span className="summary-hint">No run selected</span>}
    </div>
    <div className="metrics">
      <div className="metric"><span>Status</span><strong className="metric-state"><i data-active={!!run} />{state}</strong></div>
      <div className="metric metric-progress"><span>Progress</span><strong>{progress}%</strong>
        <div className="progress-track" role="progressbar" aria-label="Run progress" aria-valuenow={progress} aria-valuemin={0} aria-valuemax={100}><i style={{ width: progress + '%' }} /></div>
      </div>
      <div className="metric"><span>Tasks</span><strong>{done} <small>/ {total}</small></strong></div>
      <div className="metric"><span>Time</span><strong>{duration(run)}</strong></div>
      <div className="metric" title="Phase 1 uses mock outputs and reports no model cost."><span>Cost</span><strong>{run ? 'N/A' : '—'}</strong></div>
    </div>
    {expanded && run && step === null && <div className="result-details">
      <div className="result-section">
        <div className="result-heading"><h3>Final result</h3><div className="report-actions">
          <button type="button" onClick={copy} disabled={step !== null}><Icon name="copy" size={14} /> Copy report</button>
          <button type="button" onClick={download} disabled={step !== null}><Icon name="download" size={14} /> Download report</button>
        </div></div>
        <pre>{step !== null ? 'Result will appear after the wave replay.' : run.final_result || 'No result yet.'}</pre>
      </div>
      <div className="approval-section">
        <h3>Approvals <span>{run.approvals.length}</span></h3>
        {run.approvals.length === 0 && <p>No decisions requested.</p>}
        {run.approvals.map(item => <div className="approval-row" key={item.id}>
          <div><strong>{item.action}</strong><span className="approval-state" data-status={item.status}>{item.status}</span></div>
          {item.status === 'pending' && <div className="approval-actions">
            <button type="button" disabled={busy || step !== null} onClick={() => void onDecide(item.id, 'approve')}>Approve</button>
            <button type="button" disabled={busy || step !== null} onClick={() => void onDecide(item.id, 'reject')}>Reject</button>
          </div>}
        </div>)}
        <p>Decisions are recorded by the API. No external action is taken.</p>
      </div>
    </div>}
    {notice && <div className="notice" role="status">{notice}</div>}
  </section>
}

export default function App() {
  const workflow = useWorkflow()
  const [theme, setTheme] = useState<Theme>(initialTheme)
  const [leftCollapsed, setLeftCollapsed] = useState(() => readSetting('sidebar') === 'closed')
  const [rightCollapsed, setRightCollapsed] = useState(() => readSetting('inspector') === 'closed')
  const [view, setView] = useState<'workflow' | 'executions'>('workflow')
  const [selected, setSelected] = useState('orchestrator')
  const [step, setStep] = useState<number | null>(null)
  const canvasHeader = useRef<HTMLDivElement>(null)
  const { run } = workflow
  const catalogueAgents = workflow.agents.length ? workflow.agents : DEFAULT_AGENTS
  // A disabled agent can still appear in a historical run.
  const agents = [...catalogueAgents]
  for (const task of run?.tasks ?? []) {
    if (!agents.some(agent => agent.slug === task.agent.slug)) agents.push(task.agent)
  }
  if (!agents.some(agent => agent.slug === 'orchestrator')) {
    agents.unshift({ ...DEFAULT_AGENTS[0], enabled: false })
  }
  const node = getNode(selected, agents, run, step)
  const statuses = getStatuses(agents, run, step)

  useEffect(() => {
    document.documentElement.dataset.theme = theme.toLowerCase()
    saveSetting('theme', theme)
  }, [theme])
  useEffect(() => { saveSetting('sidebar', leftCollapsed ? 'closed' : 'open') }, [leftCollapsed])
  useEffect(() => { saveSetting('inspector', rightCollapsed ? 'closed' : 'open') }, [rightCollapsed])
  useEffect(() => {
    if (step === null) return
    const waves = [...new Set(run?.tasks.map(t => t.wave) ?? [])].sort((a, b) => a - b)
    const next = waves.find(wave => wave > step) ?? null
    const timer = setTimeout(() => setStep(next), 750)
    return () => clearTimeout(timer)
  }, [step, run])

  async function execute() {
    const created = await workflow.execute()
    if (created) {
      setView('workflow'); setSelected('orchestrator')
      if (created.status === 'done' && created.tasks.length && !window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
        setStep(Math.min(...created.tasks.map(task => task.wave)))
      }
      revealCanvas()
    }
  }
  async function openRun(id: number) {
    if (await workflow.openRun(id)) {
      setStep(null); setView('workflow'); setSelected('final'); revealCanvas()
    }
  }
  function revealCanvas() {
    if (window.matchMedia('(max-width: 760px)').matches) {
      requestAnimationFrame(() => canvasHeader.current?.scrollIntoView({
        block: 'start',
        behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth',
      }))
    }
  }
  function select(id: string) {
    setSelected(id); setView('workflow')
    if (rightCollapsed) setRightCollapsed(false)
  }
  const connected = workflow.catalogue === 'ready'
  const seeded = connected && workflow.agents.length > 0
  return <div className="app-shell" data-left={leftCollapsed ? 'closed' : 'open'} data-right={rightCollapsed ? 'closed' : 'open'}>
    <header className="topbar">
      <div className="brand"><BrandMark /><span>Hivora</span></div>
      <div className="breadcrumbs" aria-label="Breadcrumb"><span>Workflows</span><Icon name="chevron-right" size={15} /><strong>AI Agent Swarm</strong></div>
      <div className="top-actions">
        <ThemePicker theme={theme} setTheme={setTheme} />
        <button className="execute-button" type="button" onClick={() => void execute()} disabled={workflow.busy || step !== null || workflow.loading}>
          <Icon name="play" size={16} /><span>{workflow.busy ? 'Executing…' : 'Execute Workflow'}</span>
        </button>
      </div>
    </header>
    <div className="workspace-layout">
      <Sidebar agents={agents} statuses={statuses} run={run} goal={workflow.goal} setGoal={workflow.setGoal}
        selected={selected} onSelect={select} collapsed={leftCollapsed} onToggle={() => setLeftCollapsed(v => !v)}
        view={view} onView={setView} busy={workflow.busy || step !== null} />
      <main className="workspace-main">
        <div className="workspace-header" ref={canvasHeader}>
          <div className="workspace-name">
            <div className="workspace-icon"><Icon name={view === 'workflow' ? 'network' : 'history'} size={21} /></div>
            <div><h1>{view === 'workflow' ? 'Workflow canvas' : 'Execution history'}</h1>
              <p>{view === 'workflow' ? `${agents.length + 2} nodes · ${agents.length} agents` : 'Previous workflow runs'}</p>
            </div>
          </div>
          <div className="connection" title={seeded ? 'Agent catalogue loaded from Django' : 'Connect and seed the Django API'}>
            <i data-connected={seeded} /><span>{workflow.loading ? 'Connecting' : seeded ? 'API connected' : connected ? 'Agents not seeded' : 'API unavailable'}</span>
          </div>
        </div>
        {connected && !workflow.agents.length && <div className="error-banner" role="status"><Icon name="alert-circle" size={16} />
          <span>No agents found. Run the Django seed_agents command, then retry.</span>
          <button type="button" onClick={() => void workflow.reloadAgents()}>Retry</button>
        </div>}
        {workflow.error && <div className="error-banner" role="alert"><Icon name="alert-circle" size={16} />
          <span>{workflow.error}</span>
          {!connected && <button type="button" onClick={() => void workflow.reloadAgents()}>Retry</button>}
          <button type="button" aria-label="Dismiss error" onClick={workflow.clearError}><Icon name="x" size={15} /></button>
        </div>}
        {view === 'workflow' ? <>
          <div className="editor-body">
            <Canvas agents={agents} run={run} goal={workflow.goal} selected={selected} onSelect={select} replayStep={step} fitKey={Number(leftCollapsed) + 2 * Number(rightCollapsed)} />
            <Inspector node={node} run={run} collapsed={rightCollapsed} onToggle={() => setRightCollapsed(v => !v)} />
          </div>
          <RunSummary key={run?.id ?? 'empty'} run={run} step={step} busy={workflow.busy} onDecide={workflow.decide} />

        </> : <History runs={workflow.runs} loading={workflow.historyLoading} onOpen={id => void openRun(id)}
          onRefresh={() => void workflow.refreshHistory()} error={workflow.historyError}
          hasMore={workflow.hasMore} onMore={() => void workflow.loadMoreHistory()} />}
      </main>
    </div>
  </div>
}
