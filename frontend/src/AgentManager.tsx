import { useEffect, useState, type FormEvent } from 'react'
import type { ManagedAgent } from './types'
import { Icon } from './Icon'

type AgentData = Omit<ManagedAgent, 'id'>
type AgentChanges = Partial<Omit<AgentData, 'slug'>>
type Props = {
  agents: ManagedAgent[]
  loading: boolean
  error: string | null
  busy: boolean
  onRefresh: () => void
  onSave: (data: AgentData, originalSlug?: string, changes?: AgentChanges) => Promise<ManagedAgent | null>
}

const blank: AgentData = {
  name: '', slug: '', role: '', description: '', system_prompt: '', model: 'groq',
  icon: 'bot', color: '#5E9188', enabled: true, sort_order: 0,
}
const icons = ['bot', 'workflow', 'code-xml', 'clipboard-check', 'search', 'panels-top-left',
  'graduation-cap', 'gamepad-2', 'chart-no-axes-combined', 'file-text', 'layers']
const models = ['groq', 'gemini', 'openrouter', 'openai/gpt-oss-20b', 'openai/gpt-oss-120b', 'gemini-3.5-flash-lite', 'gemini-3.8-flash', 'openrouter/free']
function slugify(value: string) {
  return value.toLowerCase().trim().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 50).replace(/-+$/g, '')
}

function AgentForm({ agent, busy, onSave, onCancel }: {
  agent: ManagedAgent | null
  busy: boolean
  onSave: Props['onSave']
  onCancel: () => void
}) {
  const [form, setForm] = useState<AgentData>(() => {
    if (!agent) return { ...blank }
    const { id: _id, ...data } = agent
    return data
  })
  // Compare against the values actually presented when this form opened.
  // A catalogue refresh must not turn untouched fields into PATCH writes.
  const [original] = useState(form)
  const [slugEdited, setSlugEdited] = useState(!!agent)
  const [dirty, setDirty] = useState(false)
  const [formError, setFormError] = useState('')
  function update<K extends keyof AgentData>(key: K, value: AgentData[K]) {
    setDirty(true)
    setForm(old => ({ ...old, [key]: value }))
  }
  useEffect(() => {
    if (!dirty) return
    const beforeUnload = (e: BeforeUnloadEvent) => { e.preventDefault(); e.returnValue = '' }
    window.addEventListener('beforeunload', beforeUnload)
    return () => window.removeEventListener('beforeunload', beforeUnload)
  }, [dirty])
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    if (busy) return
    const changes = agent ? Object.fromEntries(
      Object.entries(form).filter(([key, value]) => key !== 'slug' && value !== original[key as keyof AgentData]),
    ) as AgentChanges : undefined
    if (agent && !Object.keys(changes ?? {}).length) { setDirty(false); setFormError(''); return }
    if ((!agent || changes?.system_prompt !== undefined) && form.system_prompt.includes('[REDACTED]')) {
      setFormError('Replace the redacted prompt with a complete prompt before saving.')
      return
    }
    setFormError('')
    const saved = await onSave(form, agent?.slug, changes)
    if (saved) setDirty(false)
  }
  function cancel() {
    if (!dirty || window.confirm('Discard unsaved agent changes?')) onCancel()
  }
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !e.defaultPrevented) { e.preventDefault(); if (!busy) cancel() }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  })
  return <form className="agent-form" data-dirty={dirty} onSubmit={submit}>
    <div className="agent-form-heading"><div><h2>{agent ? 'Edit agent' : 'Create agent'}</h2>
      <p>{agent ? 'Update this agent for future workflows.' : 'Add a specialist to the agent catalogue.'}</p></div>
      <button type="button" onClick={cancel} disabled={busy}>Cancel</button>
    </div>
    <fieldset className="agent-form-fields" disabled={busy}><div className="agent-form-grid">
      <label>Name<input required maxLength={100} value={form.name} onChange={e => {
        const name = e.target.value
        setDirty(true)
        setForm(old => ({ ...old, name, ...(!slugEdited ? { slug: slugify(name) } : {}) }))
      }} /></label>
      <label>Slug<span className="field-hint">Short ID used in URLs and step references, e.g. code-reviewer. Lowercase letters, numbers and dashes.</span><input required maxLength={50} pattern="[a-z0-9]+(?:-[a-z0-9]+)*"
        title="Lowercase letters, numbers and single hyphens" value={form.slug} disabled={!!agent}
        onChange={e => { setSlugEdited(true); update('slug', e.target.value) }} /></label>
      <label>Role<input required maxLength={120} value={form.role} onChange={e => update('role', e.target.value)} /></label>
      <label>Model<select value={form.model} onChange={e => update('model', e.target.value)}>
        {[...new Set([...models, form.model])].map(model => <option value={model} key={model}>{model}</option>)}
      </select></label>
      <label className="agent-full">Description<textarea required maxLength={2000} rows={3}
        value={form.description} onChange={e => update('description', e.target.value)} /></label>
      <label className="agent-full">System prompt<span className="field-hint">The standing instructions this agent follows on every run — its role, tone and rules.</span><textarea required maxLength={8000} rows={10}
        value={form.system_prompt} onChange={e => update('system_prompt', e.target.value)} /></label>
      <label>Icon<select value={form.icon} onChange={e => update('icon', e.target.value)}>
        {[...new Set([...icons, form.icon])].map(icon => <option key={icon} value={icon}>{icon}</option>)}
      </select></label>
      <label>Color<input required type="color" value={form.color} onChange={e => update('color', e.target.value)} /></label>
      <label>Sort order<span className="field-hint">Lower numbers appear first in the agent list.</span><input type="number" required min={0} max={9999} value={form.sort_order}
        onChange={e => update('sort_order', Number(e.target.value))} /></label>
      <label className="agent-check"><input type="checkbox" checked={form.enabled}
        onChange={e => update('enabled', e.target.checked)} /> Enabled</label>
    </div></fieldset>
    {formError && <p className="agent-error" role="alert">{formError}</p>}
    <div className="agent-form-footer"><button className="agent-save" type="submit" disabled={busy}>
      {busy ? 'Saving…' : 'Save agent'}
    </button></div>
  </form>
}

export function AgentManager({ agents, loading, error, busy, onRefresh, onSave }: Props) {
  const [selected, setSelected] = useState<string | null>(null)
  const [creating, setCreating] = useState(false)
  const [version, setVersion] = useState(0)
  const agent = agents.find(item => item.slug === selected) ?? null
  useEffect(() => {
    if (!creating && (!selected || !agents.some(item => item.slug === selected)) && agents.length) {
      setSelected(agents[0].slug)
    }
  }, [agents, creating, selected])
  function choose(slug: string | null) {
    // Ask before replacing a dirty form using the same cancel path.
    const form = document.querySelector<HTMLFormElement>('.agent-form')
    if (form?.dataset.dirty === 'true' && !window.confirm('Discard unsaved agent changes?')) return
    setCreating(slug === null)
    setSelected(slug)
    setVersion(v => v + 1)
  }
  async function save(data: AgentData, slug?: string, changes?: AgentChanges) {
    const saved = await onSave(data, slug, changes)
    if (saved) { setCreating(false); setSelected(saved.slug); setVersion(v => v + 1) }
    return saved
  }
  return <section className="agent-manager" aria-label="Agent management">
    <div className="agent-list">
      <div className="agent-list-heading"><h2>Catalogue</h2><button type="button" onClick={() => choose(null)} disabled={busy}>New agent</button></div>
      <p className="agent-help">Shared specialist agents that run every workflow. Changes here apply to future runs for all accounts; existing runs keep the plan they started with.</p>
      {loading && <div className="hp-skeleton" role="status" aria-label="Loading agents"><i /><i /><i /></div>}
      {error && <div role="alert" className="agent-error">{error} <button type="button" onClick={onRefresh}>Retry</button></div>}
      {!loading && !error && !agents.length && <p>No agents yet. Create a specialist to get started.</p>}
      {agents.map(item => <button type="button" className="agent-list-item" key={item.slug}
        aria-label={`Edit ${item.name}`} aria-pressed={!creating && selected === item.slug}
        disabled={busy} onClick={() => choose(item.slug)}>
        <Icon name={item.icon} size={17} /><span><strong>{item.name}</strong><small>{item.enabled ? item.role : 'Disabled'}</small></span>
      </button>)}
    </div>
    <div className="agent-editor">
      {(creating || agent) ? <AgentForm key={`${creating ? 'new' : selected}-${version}`}
        agent={creating ? null : agent} busy={busy} onSave={save}
        onCancel={() => { setCreating(false); setSelected(agents[0]?.slug ?? null); setVersion(v => v + 1) }} />
        : <p className="agent-empty">Select an agent or create a new specialist.</p>}
    </div>
  </section>
}
