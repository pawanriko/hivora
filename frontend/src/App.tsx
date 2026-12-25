import { RunTrace } from './RunTrace'
import { ArtifactPreview, artifactTasks } from './ArtifactPreview'
import { StepActions, type StepActionsProps } from './StepActions'
import { Skeleton } from './Skeleton'
import { useEffect, useRef, useState } from 'react'
import { BrandMark, Icon } from './Icon'
import { Canvas } from './Canvas'
import { History, Inspector, Sidebar } from './Panels'
import { AgentManager } from './AgentManager'
import { useAuth } from './Auth'
import { DEFAULT_AGENTS, getNode, getStatuses } from './graph'
import { useWorkflow } from './useWorkflow'
import { api, ApiError, isProviderKeyRequired, PROVIDER_KEY_REQUIRED_MESSAGE } from './api'
import { Providers, Audit } from './Operations'
import { Automations } from './Automations'
import { ConnectPanel, ConnectorsPanel, OnboardingWizard, Tour } from './Setup'
import { AutomationChat } from './AutomationChat'
import { Templates } from './Templates'
import { totalTokens, tokenBreakdown } from './usage'
import type { RunDetail, Usage, UserProfile, WorkspaceView } from './types'
import './app.css'

const themes = [
  { name: 'Dark', swatches: ['#14191e', '#293239', '#7ac9b1'] },
  { name: 'Light', swatches: ['#f5f7f7', '#dce5e4', '#167e69'] },
  { name: 'Purple', swatches: ['#1c1829', '#332b43', '#b8a2e6'] },
  { name: 'Ocean', swatches: ['#12232c', '#253d49', '#76c4d9'] },
  { name: 'Sunset', swatches: ['#261b1b', '#42302b', '#e4ab83'] },
  { name: 'Mono', swatches: ['#000000', '#555555', '#ffffff'] },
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
      if (event.key === 'Escape') { event.preventDefault(); setOpen(false); trigger.current?.focus() }
    }
    document.addEventListener('pointerdown', outside)
    document.addEventListener('keydown', key)
    return () => {
      document.removeEventListener('pointerdown', outside)
      document.removeEventListener('keydown', key)
    }
  }, [open])
  return <div className="theme-picker" ref={wrapper}>
    <button type="button" className="header-button header-button-compact" aria-label="Change theme" aria-expanded={open}
      aria-controls="theme-menu" ref={trigger} onClick={() => setOpen(v => !v)}>
      <Icon name="palette" size={14} /><span>Theme</span><Icon name="chevron-down" size={12} />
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

function ProfileMenu({ username, isOwner, loggingOut, disabled, onLogout, onReplayTour, onOpenSetup }: {
  username: string; isOwner: boolean; loggingOut: boolean; disabled: boolean; onLogout: () => void
  onReplayTour: () => void; onOpenSetup: () => void
}) {
  const { regenerate } = useAuth()
  const [open, setOpen] = useState(false)
  const wrapper = useRef<HTMLDivElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    if (!open) return
    function outside(event: PointerEvent) {
      if (!wrapper.current?.contains(event.target as Node)) setOpen(false)
    }
    function key(event: KeyboardEvent) {
      if (event.key === 'Escape') { event.preventDefault(); setOpen(false); trigger.current?.focus() }
    }
    document.addEventListener('pointerdown', outside)
    document.addEventListener('keydown', key)
    return () => {
      document.removeEventListener('pointerdown', outside)
      document.removeEventListener('keydown', key)
    }
  }, [open])
  const initial = (username.trim()[0] ?? 'P').toUpperCase()
  return <div className="profile-menu-wrap" ref={wrapper}>
    <button type="button" className="header-button header-button-compact profile-button"
      aria-label={`Profile: ${username}`} aria-expanded={open} aria-controls="profile-menu"
      ref={trigger} onClick={() => setOpen(v => !v)}>
      <span className="profile-avatar" aria-hidden="true">{initial}</span>
      <span className="profile-name">{username}</span>
      <Icon name="chevron-down" size={12} />
    </button>
    {open && <div className="profile-menu" id="profile-menu" role="group" aria-label="Profile">
      <div className="profile-menu-head">
        <span className="profile-avatar profile-avatar-large" aria-hidden="true">{initial}</span>
        <span className="profile-menu-user"><strong>{username}</strong><small>{isOwner ? 'Owner' : 'Member'}</small></span>
      </div>
      <button type="button" className="profile-action" onClick={() => { setOpen(false); onOpenSetup() }}>
        Setup &amp; connectors
      </button>
      <button type="button" className="profile-action" onClick={() => { setOpen(false); onReplayTour() }}>
        Replay tour
      </button>
      {!isOwner && <button type="button" className="profile-action" disabled={disabled || loggingOut}
        onClick={() => { setOpen(false); void regenerate() }}>Regenerate recovery code</button>}
      <button type="button" className="profile-action profile-logout" disabled={disabled || loggingOut}
        onClick={() => { setOpen(false); onLogout() }}>
        {loggingOut ? 'Signing out…' : 'Sign out'}
      </button>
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
  // Do not allow text copied from a model or user to become active Markdown.
  const code = (text: string) => text.split(/\r\n|\r|\n/).map(line => '    ' + line).join('\n')
  const counted = (total: number | null | undefined, known: number | null | undefined) =>
    total == null ? (known == null ? 'not reported' : `not reported (reported subtotal: ${known})`) : String(total)
  const usage = (record: Usage) => [
    '- Prompt tokens: ' + counted(record.prompt_tokens, record.known_prompt_tokens),
    '- Completion tokens: ' + counted(record.completion_tokens, record.known_completion_tokens),
    '- Total tokens: ' + totalTokens(record),
    '- Recorded logical provider calls: ' + (record.usage_calls ?? 'not reported'),
  ]
  return [
    `# Hivora run #${run.id}`, '',
    '- Status: ' + run.status, '- Created: ' + run.created_at, '- Finished: ' + (run.finished_at ?? 'not finished'),
    ...usage(run), '', '## Goal', '', code(run.goal), '', '## Result', '', code(run.final_result || '(no result yet)'),
    '', '## Tasks', ...(run.tasks.length ? run.tasks.flatMap(t => [
      '', `### Task #${t.id} · Wave ${t.wave}`, '', '- Status: ' + t.status,
      '- Started: ' + (t.started_at ?? 'not started'), '- Finished: ' + (t.finished_at ?? 'not finished'),
      ...usage(t), '', 'Agent:', '', code(t.agent.name), '', 'Title:', '', code(t.title),
      '', 'Instruction:', '', code(t.instruction), '', 'Output:', '', code(t.output || '(no output yet)'),
    ]) : ['', 'No tasks recorded.']),
    '', '## Approvals', '', 'Step approvals resume paused runs. External action decisions are records only.',
    ...(run.approvals.length ? run.approvals.flatMap(a => [
      '', `### Approval #${a.id}`, '', '- Status: ' + a.status, '- Created: ' + a.created_at, '', code(a.action),
    ]) : ['', 'No approvals recorded.']),
  ].join('\n') + '\n'
}

/** A failed run that only failed because no provider key is connected. */
function runNeedsProviderKey(run: RunDetail | null): boolean {
  if (!run || run.status !== 'failed') return false
  return /provider_key_required|missing_key|key not configured|no provider key|add (a |your )?(free )?(provider )?key/i
    .test(run.final_result)
}

/** Human wording for a failed run — never bare missing_key jargon. */
function humanRunFailure(run: RunDetail): string {
  if (runNeedsProviderKey(run)) {
    // Keep a backend human message when it carries no code jargon.
    return /provider_key_required|missing_key|key not configured|All providers unavailable/i.test(run.final_result)
      ? PROVIDER_KEY_REQUIRED_MESSAGE
      : run.final_result
  }
  return run.final_result
}

function RunSummary({ run, step, busy, onDecide, onRetry, onOpenConnectors, onRerun }: StepActionsProps & {
  run: RunDetail | null; step: number | null
  onOpenConnectors: () => void; onRerun: (id: number) => void
}) {
  const [expanded, setExpanded] = useState(true)
  const [notice, setNotice] = useState('')
  const [downloading, setDownloading] = useState(false)
  const downloadRequest = useRef<AbortController | null>(null)
  useEffect(() => () => downloadRequest.current?.abort(), [])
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
  async function download(format: 'json' | 'md') {
    if (!run || downloadRequest.current) return
    const request = new AbortController()
    downloadRequest.current = request
    setDownloading(true)
    setNotice('')
    try {
      const file = await api.exportRun(run.id, format, request.signal).catch(err => {
        // Older servers only offered the client-side Markdown report.
        if (format !== 'md' || !(err instanceof ApiError) || ![404, 405].includes(err.status)) throw err
        setNotice('Server export unavailable. Downloaded the displayed snapshot.')
        return new Blob([report(run)], { type: 'text/markdown;charset=utf-8' })
      })
      if (request.signal.aborted) return
      const url = URL.createObjectURL(file)
      const link = document.createElement('a')
      link.href = url
      link.download = `hivora-run-${run.id}.${format}`
      link.click()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
    } catch (error) {
      if (!request.signal.aborted) setNotice(error instanceof Error ? error.message : 'Download failed.')
    } finally {
      downloadRequest.current = null
      if (!request.signal.aborted) setDownloading(false)
    }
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
    {busy && <Skeleton label="Updating workflow" shape="line" />}
    <div className="metrics">
      <div className="metric"><span>Status</span><strong className="metric-state"><i data-active={!!run} />{state}</strong></div>
      <div className="metric metric-progress"><span>Progress</span><strong>{progress}%</strong>
        <div className="progress-track" role="progressbar" aria-label="Run progress" aria-valuenow={progress} aria-valuemin={0} aria-valuemax={100}><i style={{ width: progress + '%' }} /></div>
      </div>
      <div className="metric"><span>Tasks</span><strong>{done} <small>/ {total}</small></strong></div>
      <div className="metric"><span>Time</span><strong>{duration(run)}</strong></div>
      <div className="metric metric-tokens"><span>Total tokens</span>
        <strong>{run ? totalTokens(run) : '—'}</strong>
        {run && <span>{tokenBreakdown(run)}</span>}
      </div>
    </div>
    {step === null && run?.status === 'failed' && runNeedsProviderKey(run) &&
      <div className="error-banner" role="alert">
        <Icon name="alert-circle" size={16} />
        <span><strong>Add a free provider key to run this workflow.</strong>{' '}
          {humanRunFailure(run)}</span>
        <button type="button" onClick={onOpenConnectors}>Add a free key in Connectors</button>
        <button type="button" disabled={busy} onClick={() => onRerun(run.id)}>Retry run</button>
      </div>}
    {step === null && run?.status === 'failed' && !runNeedsProviderKey(run) &&
      run.final_result.startsWith('All providers unavailable (') &&
      <div role="alert" style={{ overflowWrap: 'anywhere' }}>
        <strong>Provider checks failed. Review your keys in Connectors, then retry.</strong>
        <ul>{run.final_result.slice('All providers unavailable ('.length).replace(/\)\.$/, '').split('; ')
          .map((reason, index) => <li key={index}>{reason.replace(/\s*\((?:missing_key|provider_key_required)\)/g, '')}</li>)}</ul>
        <button type="button" onClick={onOpenConnectors}>Open Connectors</button>{' '}
        <button type="button" disabled={busy} onClick={() => onRerun(run.id)}>Retry run</button>
      </div>}
    {run && step === null && <StepActions run={run} busy={busy} onDecide={onDecide} onRetry={onRetry} />}
    {expanded && run && step === null && <div className="result-details">
      <div className="result-section">
        <div className="result-heading"><h3>Final result</h3><div className="report-actions">
          <button type="button" onClick={copy} disabled={step !== null}><Icon name="copy" size={14} /> Copy report</button>
          <button type="button" aria-label="Download report" title="Download Markdown report" onClick={() => void download('md')} disabled={downloading}>
            <Icon name="download" size={14} /> Markdown
          </button>
          <button type="button" aria-label="Download JSON" title="Download JSON" onClick={() => void download('json')} disabled={downloading}>
            <Icon name="download" size={14} /> JSON
          </button>
        </div></div>
        <pre>{step !== null ? 'Result will appear after the wave replay.' : humanRunFailure(run) || 'No result yet.'}</pre>
      </div>
      <div className="approval-section">
        <h3>Approvals <span>{run.approvals.length}</span></h3>
        {run.approvals.length === 0 && <p>No decisions requested.</p>}
        {run.approvals.map(item => <div className="approval-row" key={item.id}>
          <div><strong>{item.action}</strong><span className="approval-state" data-status={item.status}>{item.status}</span></div>
          {item.task_id == null && item.status === 'pending' && <div className="approval-actions">
            <button type="button" disabled={busy || step !== null} onClick={() => void onDecide(item.id, 'approve')}>Approve</button>
            <button type="button" disabled={busy || step !== null} onClick={() => void onDecide(item.id, 'reject')}>Reject</button>
          </div>}
        </div>)}
        {run.approvals.some(item => item.task_id == null) &&
          <p>External action requests are recorded only. Approval does not perform the action.</p>}
      </div>
    </div>}
    {run && step === null && artifactTasks(run.tasks).map(task =>
      <ArtifactPreview key={task.id} task={task} runId={run.id} />)}
    {run && step === null && <RunTrace run={run} />}
    {notice && <div className="notice" role="status">{notice}</div>}
  </section>
}

const views = {
  workflow: { title: 'Workflow canvas', icon: 'network', description: 'Give a goal — AI helpers plan and do the work' },
  templates: { title: 'Templates', icon: 'layers', description: 'Ready-made automations. Pick one, tweak it, done.' },
  chat: { title: 'Automation chat', icon: 'message-circle', description: 'Ask anything, or describe a task in plain words' },
  agents: { title: 'Agent management', icon: 'layers', description: 'Manage your specialist catalog' },
  automations: { title: 'Automations', icon: 'zap', description: 'Tasks that run by themselves — run now or schedule them' },
  executions: { title: 'Execution history', icon: 'history', description: 'Everything you ran before, newest first' },
  providers: { title: 'Providers', icon: 'activity', description: 'Check model access and usage' },
  connectors: { title: 'Connectors', icon: 'network', description: 'Settings, API keys and connected tools' },
  audit: { title: 'Audit log', icon: 'list-checks', description: 'Your activity, newest first' },
}

export default function App() {
  const [view, setView] = useState<WorkspaceView>('workflow')
  const workflow = useWorkflow(view === 'workflow')
  const { username, isOwner, logout, loggingOut } = useAuth()
  const [theme, setTheme] = useState<Theme>(initialTheme)
  const [leftCollapsed, setLeftCollapsed] = useState(() => readSetting('sidebar') === 'closed')
  const [rightCollapsed, setRightCollapsed] = useState(() => readSetting('inspector') === 'closed')
  const [toast, setToast] = useState('')
  const [selected, setSelected] = useState('orchestrator')
  const [step, setStep] = useState<number | null>(null)
  const [profile, setProfile] = useState<UserProfile | null>(null)
  const [showCrews, setShowCrews] = useState(false)
  const [showWizard, setShowWizard] = useState(false)
  const [showTour, setShowTour] = useState(false)
  const tourReturnView = useRef<WorkspaceView | null>(null)
  useEffect(() => {
    let live = true
    api.profile().then(p => {
      if (!live) return
      setProfile(p)
      if (!p.onboarding_completed) setShowWizard(true)
      else if (!p.tour_completed) setShowTour(true)
    }).catch(() => { /* Profile is optional; never lock the owner out. */ })
    return () => { live = false }
  }, [])
  function finishWizard(p: UserProfile) {
    setProfile(p); setShowWizard(false)
    if (!p.tour_completed) { tourReturnView.current = 'workflow'; setShowTour(true) }
  }
  function startTour() {
    tourReturnView.current = view
    setShowTour(true)
  }
  function finishTour() {
    setShowTour(false)
    if (tourReturnView.current) setView(tourReturnView.current)
    tourReturnView.current = null
    void api.updateProfile({ tour_completed: true })
      .then(setProfile).catch(() => {})
  }
  const canvasHeader = useRef<HTMLDivElement>(null)
  const { run } = workflow
  const catalogueAgents = workflow.catalogue === 'ready' ? workflow.agents : DEFAULT_AGENTS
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
    if (view === 'agents' && isOwner) void workflow.reloadManagedAgents()
  }, [view, isOwner, workflow.reloadManagedAgents])
  useEffect(() => {
    if (workflow.error) setToast(workflow.error)
  }, [workflow.error])
  useEffect(() => {
    if (!toast) return
    const timer = setTimeout(() => setToast(''), 4500)
    return () => clearTimeout(timer)
  }, [toast])
  useEffect(() => {
    if (step === null) return
    const waves = [...new Set(run?.tasks.map(t => t.wave) ?? [])].sort((a, b) => a - b)
    const next = waves.find(wave => wave > step) ?? null
    const timer = setTimeout(() => setStep(next), 750)
    return () => clearTimeout(timer)
  }, [step, run])

  async function execute() {
    if (view === 'agents' && document.querySelector('.agent-form[data-dirty="true"]') &&
      !window.confirm('Discard unsaved agent changes before executing?')) return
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
  async function rerun(id: number) {
    const created = await workflow.rerun(id)
    if (created) {
      setStep(null); setView('workflow'); setSelected('orchestrator')
      setToast('Workflow queued'); revealCanvas()
    }
  }
  async function deleteRun(id: number) {
    const deleted = await workflow.deleteRun(id)
    if (deleted) setToast('Execution deleted')
    return deleted
  }
  async function saveAgent(
    data: Parameters<typeof workflow.saveAgent>[0], slug?: string,
    changes?: Parameters<typeof workflow.saveAgent>[2],
  ) {
    const saved = await workflow.saveAgent(data, slug, changes)
    if (saved) setToast(slug ? 'Agent updated' : 'Agent created')
    return saved
  }
  function changeView(next: typeof view) {
    if (next === view) return
    if (view === 'agents' && document.querySelector('.agent-form[data-dirty="true"]') &&
      !window.confirm('Discard unsaved agent changes?')) return
    if (next === 'executions') void workflow.refreshHistory()
    setView(next)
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
  useEffect(() => {
    function keydown(event: KeyboardEvent) {
      if (event.defaultPrevented || event.repeat) return
      if (event.target instanceof Element && event.target.closest('.step-review, dialog[open]')) return
      if ((event.ctrlKey || event.metaKey) && event.key === 'Enter' && view === 'workflow') {
        event.preventDefault()
        if (!workflow.busy && !workflow.loading && workflow.catalogue === 'ready' &&
          workflow.agents.some(a => a.slug === 'orchestrator') && step === null) {
          void execute()
        }
      } else if (event.key === 'Escape' && view === 'workflow') {
        if (!rightCollapsed) setRightCollapsed(true)
        else if (!leftCollapsed) setLeftCollapsed(true)
      }
    }
    window.addEventListener('keydown', keydown)
    return () => window.removeEventListener('keydown', keydown)
  })
  const connected = workflow.catalogue === 'ready'
  const seeded = connected && workflow.agents.length > 0
  const readyToExecute = connected && workflow.agents.some(agent => agent.slug === 'orchestrator')
  return <div className="app-shell" data-left={leftCollapsed ? 'closed' : 'open'} data-right={rightCollapsed ? 'closed' : 'open'}>
    <a className="skip-content" href="#workspace">Skip to workspace</a>
    <header className="topbar">
      <div className="brand"><BrandMark /><span>Hivora</span></div>
      <div className="breadcrumbs" aria-label="Breadcrumb"><span>Workflows</span><Icon name="chevron-right" size={15} /><strong>AI Agent Swarm</strong></div>
      <div className="top-actions">
        <ThemePicker theme={theme} setTheme={setTheme} />
        <ProfileMenu username={profile?.display_name || username} isOwner={isOwner} loggingOut={loggingOut} disabled={workflow.busy}
          onReplayTour={startTour}
          onOpenSetup={() => changeView('connectors')}
          onLogout={() => {
          if (view !== 'agents' || !document.querySelector('.agent-form[data-dirty="true"]') ||
            window.confirm('Discard unsaved agent changes and sign out?')) void logout()
        }} />
        <button className="execute-button" type="button" aria-label={workflow.busy ? 'Executing workflow' : 'Execute Workflow'}
          title="Execute workflow (Ctrl+Enter)" onClick={() => void execute()}
          disabled={workflow.busy || step !== null || workflow.loading || !readyToExecute}>
          <Icon name="play" size={16} /><span className="execute-label-full">{workflow.busy ? 'Executing…' : 'Execute Workflow'}</span>
          <span className="execute-label-short" aria-hidden="true">{workflow.busy ? 'Working…' : 'Execute'}</span>
        </button>
      </div>
    </header>
    <div className="workspace-layout">
      <Sidebar agents={agents} loading={workflow.loading} statuses={statuses} run={run} goal={workflow.goal} setGoal={workflow.setGoal}
        limits={workflow.limits} setLimits={workflow.setLimits}
        selected={selected} onSelect={select} collapsed={leftCollapsed} onToggle={() => setLeftCollapsed(v => !v)}
        view={view} onView={changeView} busy={workflow.busy || step !== null} />
      <main className="workspace-main" tabIndex={-1} id="workspace">
        <div className="workspace-header" ref={canvasHeader}>
          <div className="workspace-name">
            <div className="workspace-icon"><Icon name={views[view].icon} size={21} /></div>
            <div><h1>{views[view].title}</h1>
              <p>{view === 'workflow' ? `${agents.length + 2} nodes · ${agents.length} agents`
                : view === 'agents' && !isOwner ? 'Browse your specialist catalog'
                : views[view].description}</p>
            </div>
          </div>
          {(view === 'automations' || (view === 'workflow' && !run)) && <button type="button" className="crew-launch"
            aria-haspopup="dialog" onClick={() => { changeView('automations'); setShowCrews(true) }}>
            <Icon name="layout-grid" size={16} /> Crew templates
          </button>}
          <div className="connection" title={seeded ? 'Agent catalog loaded from Django' : 'Connect and seed the Django API'}>
            <i data-connected={seeded} /><span>{workflow.loading ? 'Connecting' : seeded ? 'API connected' : connected ? 'Agents not seeded' : 'API unavailable'}</span>
          </div>
        </div>
        {connected && !workflow.agents.length && <div className="error-banner" role="status"><Icon name="alert-circle" size={16} />
          <span>No agents found. Run the Django seed_agents command, then retry.</span>
          <button type="button" onClick={() => void workflow.reloadAgents()}>Retry</button>
        </div>}
        {seeded && !readyToExecute && <div className="error-banner" role="status"><Icon name="alert-circle" size={16} />
          <span>{isOwner
            ? 'Enable the Orchestrator in Agents before executing a workflow.'
            : 'The Orchestrator is unavailable right now. Try again later.'}</span>
          {isOwner && <button type="button" onClick={() => changeView('agents')}>Manage agents</button>}
        </div>}
        {workflow.error && <div className="error-banner" role="alert"><Icon name="alert-circle" size={16} />
          <span>{workflow.errorCode === 'provider_key_required' || isProviderKeyRequired(workflow.error)
            ? (isProviderKeyRequired(workflow.error) && !/provider_key_required|missing_key/.test(workflow.error)
              ? workflow.error : PROVIDER_KEY_REQUIRED_MESSAGE)
            : workflow.error}</span>
          {(workflow.errorCode === 'provider_key_required' || isProviderKeyRequired(workflow.error)) &&
            <button type="button" onClick={() => { workflow.clearError(); changeView('connectors') }}>
              Add a free key in Connectors</button>}
          {!connected && <button type="button" onClick={() => void workflow.reloadAgents()}>Retry</button>}
          <button type="button" aria-label="Dismiss error" onClick={workflow.clearError}><Icon name="x" size={15} /></button>
        </div>}
        {workflow.opening && <Skeleton label="Opening run" shape="line" />}
        {view === 'workflow' && workflow.loading ? <Skeleton label="Loading workflow" shape="canvas" />
          : view === 'workflow' ? <>
          <div className="editor-body">
            <Canvas agents={agents} run={run} goal={workflow.goal} selected={selected} onSelect={select} replayStep={step} fitKey={Number(leftCollapsed) + 2 * Number(rightCollapsed)} />
            <Inspector node={node} run={run} collapsed={rightCollapsed} onToggle={() => setRightCollapsed(v => !v)} />
          </div>
          <RunSummary key={run?.id ?? 'empty'} run={run} step={step} busy={workflow.busy} onDecide={workflow.decide} onRetry={workflow.retryStep}
            onOpenConnectors={() => changeView('connectors')} onRerun={id => void rerun(id)} />

        </> : view === 'chat' ? <AutomationChat onOpenAutomations={() => changeView('automations')} onOpenRun={id => void openRun(id)} />
          : view === 'templates' ? <Templates onOpenAutomations={() => changeView('automations')} onOpenConnectors={() => changeView('connectors')} />
          : view === 'automations' ? <Automations agents={catalogueAgents}
              showCrews={showCrews} onCloseCrews={() => setShowCrews(false)} onRun={id => void openRun(id)}
              onOpenConnectors={() => changeView('connectors')} />
          : view === 'agents' ? (isOwner
            ? <AgentManager agents={workflow.managedAgents} loading={workflow.agentsLoading}
              error={workflow.agentError} busy={workflow.busy} onRefresh={() => void workflow.reloadManagedAgents()} onSave={saveAgent} />
            : <section className="agent-manager" aria-label="Agent catalog">
                <div className="agent-list">
                  <div className="agent-list-heading"><h2>Catalog</h2></div>
                  <p className="agent-help">These built-in agents belong to your workspace. Choose them in a goal or automation.</p>
                  {workflow.loading ? <Skeleton label="Loading agents" /> : catalogueAgents.map(item => <div className="agent-list-item" key={item.slug}>
                    <Icon name={item.icon} size={17} /><span><strong>{item.name}</strong><small>{item.enabled ? item.role : 'Disabled'}</small></span>
                  </div>)}
                </div>
              </section>)
          : view === 'connectors' ? <section className="connectors-view" aria-label="Connectors">
              <ConnectPanel /><ConnectorsPanel />
            </section>
          : view === 'providers' ? <Providers />
          : view === 'audit' ? <Audit />
          : <History runs={workflow.runs} loading={workflow.historyLoading} onOpen={id => void openRun(id)}
          onRefresh={() => void workflow.refreshHistory()} error={workflow.historyError}
          hasMore={workflow.hasMore} onMore={() => void workflow.loadMoreHistory()}
          search={workflow.search} onSearch={workflow.setSearch} status={workflow.statusFilter} onStatus={workflow.setStatusFilter}
          busy={workflow.busy} onRerun={id => void rerun(id)} onDelete={deleteRun} />}
      </main>
    </div>
    {showWizard && profile && <div className="setup-overlay">
      <OnboardingWizard profile={profile} onDone={finishWizard} />
    </div>}
    {showTour && !showWizard && <Tour isOwner={isOwner} onView={changeView} onDone={finishTour} />}
    {toast && <div className="app-toast" role="status"><span>{toast}</span>
      <button type="button" aria-label="Dismiss notification" onClick={() => setToast('')}><Icon name="x" size={15} /></button>
    </div>}
  </div>
}
