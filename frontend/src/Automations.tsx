import { Webhook } from './Webhook'
import { Skeleton } from './Skeleton'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { api, ApiError, isProviderKeyRequired, PROVIDER_KEY_REQUIRED_MESSAGE } from './api'
import { CrewGallery } from './CrewGallery'
import { emptyLimits, LimitFields, limitsFrom, parseLimits } from './RunLimits'
import { Icon } from './Icon'
import type { Agent, Automation, AutomationInput } from './types'
import './automations.css'

const triggers = [
  ['manual', 'Manual only'],
  ['hourly', 'Every hour'],
  ['daily', 'Every day'],
  ['weekly', 'Every week'],
] as const

const models = [
  ['', 'Each agent’s own model'],
  ['openrouter', 'OpenRouter (free)'],
  ['gemini', 'Gemini'],
  ['groq', 'Groq'],
  ['openrouter/free', 'OpenRouter free router'],
] as const

const blank: AutomationInput = {
  name: '', goal: '', steps: [], model: '', trigger: 'manual', enabled: true, run_time: null,
}

function when(value: string | null) {
  return value ? new Date(value).toLocaleString() : '—'
}

export function Automations({ agents, onRun, showCrews, onCloseCrews, onOpenConnectors }: {
  showCrews: boolean
  onCloseCrews: () => void
  agents: Agent[]
  onRun: (runId: number) => void
  onOpenConnectors?: () => void
}) {
  const [items, setItems] = useState<Automation[] | null>(null)
  const [limits, setLimits] = useState(emptyLimits)
  const [form, setForm] = useState<AutomationInput>(blank)
  const [editing, setEditing] = useState<number | null>(null)
  const [saving, setSaving] = useState(false)
  const [runningId, setRunningId] = useState<number | null>(null)
  const [deletingId, setDeletingId] = useState<number | null>(null)
  const [confirmDeleteId, setConfirmDeleteId] = useState<number | null>(null)
  const pending = saving
  const [error, setError] = useState('')
  const [errorCode, setErrorCode] = useState<string | null>(null)
  const [notice, setNotice] = useState('')
  const specialists = agents.filter(agent => agent.slug !== 'orchestrator')

  const reloadId = useRef(0)
  async function reload() {
    const id = ++reloadId.current
    try {
      const rows = await api.automations()
      if (id === reloadId.current) setItems(rows)
    } catch (err) {
      if (id === reloadId.current) setError(err instanceof Error ? err.message : 'Could not load automations.')
    }
  }
  useEffect(() => { void reload() }, [])

  function toggleStep(slug: string) {
    setForm(current => ({
      ...current,
      approval_steps: current.approval_steps?.filter(step => step !== slug),
      steps: current.steps.includes(slug)
        ? current.steps.filter(step => step !== slug)
        : [...current.steps, slug],
    }))
  }

  function toggleApproval(slug: string) {
    setForm(current => {
      const gated = current.approval_steps ?? []
      return {
        ...current,
        approval_steps: gated.includes(slug) ? gated.filter(step => step !== slug) : [...gated, slug],
      }
    })
  }

  function resetEditor() {
    setForm(blank)
    setEditing(null)
    setLimits(emptyLimits)
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (pending) return
    setSaving(true); setError(''); setNotice('')
    try {
      const input = { ...form, ...parseLimits(limits, editing !== null) }
      if (editing === null) {
        await api.createAutomation(input)
        setNotice('Automation created.')
      } else {
        await api.updateAutomation(editing, input)
        setNotice('Automation updated.')
      }
      resetEditor()
      await reload()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not save the automation.')
    } finally { setSaving(false) }
  }

  function edit(item: Automation) {
    setEditing(item.id)
    setLimits(limitsFrom(item))
    setForm({
      name: item.name, goal: item.goal, steps: [...item.steps],
      model: item.model, trigger: item.trigger, enabled: item.enabled,
      run_time: item.run_time ?? null, approval_steps: item.approval_steps ?? [],
    })
    setError(''); setNotice('')
  }

  function cloned(item: Automation) {
    onCloseCrews()
    // Keep any draft intact and show the new copy at the top of the saved list.
    if (form === blank && limits === emptyLimits && !pending) edit(item)
    setNotice(`“${item.name}” is in your automations. Edit the goal or choose Run now.`)
    if (items === null) void reload()
    setItems(current => [item, ...(current ?? []).filter(other => other.id !== item.id)])
  }

  async function remove(item: Automation) {
    if (deletingId !== null) return
    setDeletingId(item.id); setError(''); setNotice('')
    try {
      await api.deleteAutomation(item.id)
      if (editing === item.id) { resetEditor() }
      setConfirmDeleteId(null)
      setNotice(`Automation “${item.name}” deleted.`)
      await reload()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not delete the automation.')
    } finally { setDeletingId(null) }
  }

  async function runNow(item: Automation) {
    if (runningId !== null) return
    setRunningId(item.id); setError(''); setErrorCode(null); setNotice('')
    try {
      const run = await api.runAutomation(item.id)
      setNotice(`“${item.name}” started — run #${run.id} will open in Workflow.`)
      onRun(run.id)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not start the automation.')
      setErrorCode(err instanceof ApiError ? err.code ?? null : null)
    } finally { setRunningId(null) }
  }

  return <section className="auto-view" aria-label="Automations">
    {showCrews && <CrewGallery agents={agents} onClone={cloned} onClose={onCloseCrews} />}
    <form className="auto-card auto-form" onSubmit={submit}>
      <h2>{editing === null ? 'Create automation' : 'Edit automation'}</h2>
      <label>Name
        <input value={form.name} required maxLength={120} disabled={pending}
          onChange={e => setForm({ ...form, name: e.target.value })}
          placeholder="Daily research brief" />
      </label>
      <label>Goal
        <textarea value={form.goal} required maxLength={4000} rows={3} disabled={pending}
          onChange={e => setForm({ ...form, goal: e.target.value })}
          placeholder="What should your agents do each run?" />
      </label>
      <fieldset>
        <legend>Workflow steps (agents, in order — empty lets the Orchestrator plan)</legend>
        <div className="auto-steps">
          {specialists.map(agent => <label key={agent.slug} className="auto-step">
            <input type="checkbox" checked={form.steps.includes(agent.slug)}
              disabled={pending} onChange={() => toggleStep(agent.slug)} />
            <span>{agent.name}</span>
            {form.steps.includes(agent.slug) &&
              <small>#{form.steps.indexOf(agent.slug) + 1}</small>}
          </label>)}
        </div>
      </fieldset>
      {form.steps.length > 0 && <fieldset>
        <legend>Step approvals</legend>
        {form.steps.map(slug => <label key={slug} className="gate-choice">
          <input type="checkbox" checked={form.approval_steps?.includes(slug) ?? false}
            disabled={pending} onChange={() => toggleApproval(slug)} />
          Pause before {specialists.find(agent => agent.slug === slug)?.name ?? slug}
        </label>)}
        <p className="auto-note">Open a paused run in Executions to approve, edit, or reject the next instruction.</p>
      </fieldset>}
      <LimitFields value={limits} onChange={setLimits} disabled={pending} />
      <div className="auto-row">
        <label>Trigger / schedule
          <select value={form.trigger} disabled={pending}
            onChange={e => setForm({ ...form, trigger: e.target.value as AutomationInput['trigger'] })}>
            {triggers.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        </label>
        {(form.trigger === 'daily' || form.trigger === 'weekly') && <label>Time (IST)
          <input type="time" value={form.run_time ?? ''} disabled={pending}
            aria-label="Run time (IST)"
            onChange={e => setForm({ ...form, run_time: e.target.value || null })} />
        </label>}
        <label>Provider / model
          <select value={form.model} disabled={pending}
            onChange={e => setForm({ ...form, model: e.target.value })}>
            {models.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        </label>
        <label className="auto-enabled">
          <input type="checkbox" checked={form.enabled} disabled={pending}
            onChange={e => setForm({ ...form, enabled: e.target.checked })} />
          Enabled
        </label>
      </div>
      {error && <p role="alert">
        {errorCode === 'provider_key_required' || isProviderKeyRequired(error)
          ? <>{/provider_key_required|missing_key/.test(error) ? PROVIDER_KEY_REQUIRED_MESSAGE : error}{' '}
              {onOpenConnectors && <button type="button" onClick={onOpenConnectors}>
                Add a free key in Connectors</button>}</>
          : error}
      </p>}
      {notice && <p role="status">{notice}</p>}
      <div className="auto-actions">
        <button type="submit" disabled={pending}>
          <Icon name="zap" size={15} />
          {pending ? 'Saving…' : editing === null ? 'Create automation' : 'Save changes'}
        </button>
        {editing !== null && <button type="button" disabled={pending}
          onClick={() => { resetEditor() }}>Cancel edit</button>}
      </div>
      <p className="auto-note">Scheduled automations run when Hivora is awake; on free hosting that can be after the exact time.</p>
    </form>

    <div className="auto-list">
      {items === null && !error && <Skeleton label="Loading automations" shape="card" />}
      {items !== null && items.length === 0 && <div className="auto-card"><p>Start with a crew template above or create your own automation.</p></div>}
      {(items ?? []).map(item => <article className="auto-card" key={item.id}>
        <header>
          <h3>{item.name}</h3>
          <span className="auto-badge" data-enabled={item.enabled}>
            {item.enabled ? 'Enabled' : 'Disabled'}
          </span>
        </header>
        <p title={item.goal}>{item.goal}</p>
        <dl>
          <dt>Trigger</dt><dd>{triggers.find(([v]) => v === item.trigger)?.[1] ?? item.trigger}{item.run_time ? ' · ' + item.run_time + ' IST' : ''}</dd>
          <dt>Steps</dt><dd>{item.steps.length ? item.steps.join(' → ') : 'Orchestrator plans'}</dd>
          {!!item.approval_steps?.length && <><dt>Approvals</dt><dd>{item.approval_steps.join(', ')}</dd></>}
          {item.token_limit != null && <><dt>Token limit</dt><dd>{item.token_limit.toLocaleString()}</dd></>}
          {item.cost_limit_usd != null && <><dt>Cost limit</dt><dd>${Number(item.cost_limit_usd)} per run</dd></>}
          <dt>Model</dt><dd>{item.model || 'Each agent’s own'}</dd>
          <dt>Next run</dt><dd>{when(item.next_run_at)}</dd>
          <dt>Last run</dt><dd>{when(item.last_run_at)}</dd>
        </dl>
        <Webhook id={item.id} enabled={item.enabled} />
        <div className="auto-actions">
          <button type="button" disabled={runningId !== null} onClick={() => void runNow(item)}>
            <Icon name="play" size={14} /> {runningId === item.id ? 'Starting…' : 'Run now'}
          </button>
          <button type="button" disabled={saving} onClick={() => edit(item)}>Edit</button>
          {confirmDeleteId === item.id ? <>
            <span>Delete “{item.name}”? Past runs stay.</span>
            <button type="button" className="auto-delete" disabled={deletingId !== null} onClick={() => void remove(item)}>
              {deletingId === item.id ? 'Deleting…' : 'Confirm delete'}
            </button>
            <button type="button" disabled={deletingId !== null} onClick={() => setConfirmDeleteId(null)}>Cancel</button>
          </> : <button type="button" className="auto-delete" disabled={deletingId !== null}
            onClick={() => { setConfirmDeleteId(item.id); setError('') }}>Delete</button>}
        </div>
      </article>)}
    </div>
  </section>
}
