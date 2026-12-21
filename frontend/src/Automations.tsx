import { useEffect, useState, type FormEvent } from 'react'
import { api } from './api'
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
  ['groq', 'Groq'],
  ['gemini', 'Gemini'],
  ['openrouter', 'OpenRouter (free)'],
  ['openrouter/free', 'OpenRouter free router'],
] as const

const blank: AutomationInput = {
  name: '', goal: '', steps: [], model: '', trigger: 'manual', enabled: true,
}

function when(value: string | null) {
  return value ? new Date(value).toLocaleString() : '—'
}

export function Automations({ agents, onRun }: {
  agents: Agent[]
  onRun: (runId: number) => void
}) {
  const [items, setItems] = useState<Automation[]>([])
  const [form, setForm] = useState<AutomationInput>(blank)
  const [editing, setEditing] = useState<number | null>(null)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const specialists = agents.filter(agent => agent.slug !== 'orchestrator')

  async function reload() {
    try { setItems(await api.automations()) }
    catch (err) { setError(err instanceof Error ? err.message : 'Could not load automations.') }
  }
  useEffect(() => { void reload() }, [])

  function toggleStep(slug: string) {
    setForm(current => ({
      ...current,
      steps: current.steps.includes(slug)
        ? current.steps.filter(step => step !== slug)
        : [...current.steps, slug],
    }))
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (pending) return
    setPending(true); setError(''); setNotice('')
    try {
      if (editing === null) {
        await api.createAutomation(form)
        setNotice('Automation created.')
      } else {
        await api.updateAutomation(editing, form)
        setNotice('Automation updated.')
      }
      setForm(blank); setEditing(null)
      await reload()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not save the automation.')
    } finally { setPending(false) }
  }

  function edit(item: Automation) {
    setEditing(item.id)
    setForm({
      name: item.name, goal: item.goal, steps: [...item.steps],
      model: item.model, trigger: item.trigger, enabled: item.enabled,
    })
    setError(''); setNotice('')
  }

  async function remove(item: Automation) {
    if (!window.confirm(`Delete automation “${item.name}”? Past runs stay in history.`)) return
    setPending(true); setError('')
    try {
      await api.deleteAutomation(item.id)
      if (editing === item.id) { setEditing(null); setForm(blank) }
      setNotice('Automation deleted.')
      await reload()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not delete the automation.')
    } finally { setPending(false) }
  }

  async function runNow(item: Automation) {
    setPending(true); setError('')
    try {
      const run = await api.runAutomation(item.id)
      onRun(run.id)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not start the automation.')
    } finally { setPending(false) }
  }

  return <section className="auto-view" aria-label="Automations">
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
      <div className="auto-row">
        <label>Trigger / schedule
          <select value={form.trigger} disabled={pending}
            onChange={e => setForm({ ...form, trigger: e.target.value as AutomationInput['trigger'] })}>
            {triggers.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        </label>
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
      {error && <p role="alert">{error}</p>}
      {notice && <p role="status">{notice}</p>}
      <div className="auto-actions">
        <button type="submit" disabled={pending}>
          <Icon name="zap" size={15} />
          {pending ? 'Saving…' : editing === null ? 'Create automation' : 'Save changes'}
        </button>
        {editing !== null && <button type="button" disabled={pending}
          onClick={() => { setEditing(null); setForm(blank) }}>Cancel edit</button>}
      </div>
      <p className="auto-note">Scheduled automations run when Hivora is awake; on free hosting that can be after the exact time.</p>
    </form>

    <div className="auto-list">
      {items.length === 0 && <div className="auto-card"><p>No automations yet. Create your first one.</p></div>}
      {items.map(item => <article className="auto-card" key={item.id}>
        <header>
          <h3>{item.name}</h3>
          <span className="auto-badge" data-enabled={item.enabled}>
            {item.enabled ? 'Enabled' : 'Disabled'}
          </span>
        </header>
        <p>{item.goal}</p>
        <dl>
          <dt>Trigger</dt><dd>{triggers.find(([v]) => v === item.trigger)?.[1] ?? item.trigger}</dd>
          <dt>Steps</dt><dd>{item.steps.length ? item.steps.join(' → ') : 'Orchestrator plans'}</dd>
          <dt>Model</dt><dd>{item.model || 'Each agent’s own'}</dd>
          <dt>Next run</dt><dd>{when(item.next_run_at)}</dd>
          <dt>Last run</dt><dd>{when(item.last_run_at)}</dd>
        </dl>
        <div className="auto-actions">
          <button type="button" disabled={pending} onClick={() => void runNow(item)}>
            <Icon name="play" size={14} /> Run now
          </button>
          <button type="button" disabled={pending} onClick={() => edit(item)}>Edit</button>
          <button type="button" disabled={pending} onClick={() => void remove(item)}>Delete</button>
        </div>
      </article>)}
    </div>
  </section>
}
