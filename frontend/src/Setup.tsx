import { Skeleton } from './Skeleton'
import { useEffect, useState } from 'react'
import { api } from './api'
import { BrandMark, Icon } from './Icon'
import type { Connector, ProviderConnection, ProviderKind, ProviderTestResult, UserProfile, WorkspaceView } from './types'
import './setup.css'

/* ---------- Splash ---------- */
export function Splash() {
  return <main className="splash" aria-label="Hivora welcome">
    <div className="splash-logo"><BrandMark /></div>
    <h1 className="splash-name">Hivora</h1>
    <Skeleton label="Loading Hivora" shape="line" />
    <p className="splash-msg">Welcome — your agents, one workspace.</p>
  </main>
}

/* ---------- Provider connect cards ---------- */
type FreeProvider = {
  kind: ProviderKind; label: string; hint: string
  keyUrl: string; steps: string[]; recommended?: boolean
}
const FREE_PROVIDERS: FreeProvider[] = [
  {
    kind: 'openrouter', label: 'OpenRouter', hint: 'Free models first — best starting point',
    keyUrl: 'https://openrouter.ai/keys', recommended: true,
    steps: [
      'Open the OpenRouter keys page and sign in (free account, no card needed).',
      'Click “Create Key”, name it Hivora, and copy the key.',
      'Paste it below and click Connect — Hivora tests it right away.',
    ],
  },
  {
    kind: 'gemini', label: 'Gemini', hint: 'Google AI Studio free key',
    keyUrl: 'https://aistudio.google.com/apikey',
    steps: [
      'Open Google AI Studio and sign in with your Google account.',
      'Click “Create API key” and copy the key it shows.',
      'Paste it below and click Connect — Hivora tests it right away.',
    ],
  },
  {
    kind: 'groq', label: 'Groq', hint: 'Fast free inference',
    keyUrl: 'https://console.groq.com/keys',
    steps: [
      'Open the Groq console and sign in (free account, no card needed).',
      'Click “Create API Key”, name it Hivora, and copy the key.',
      'Paste it below and click Connect — Hivora tests it right away.',
    ],
  },
]
const CODING_TOOLS: { kind: ProviderKind; label: string; hint: string }[] = [
  { kind: 'codex', label: 'Codex', hint: 'OpenAI API key' },
  { kind: 'chatgpt', label: 'ChatGPT', hint: 'OpenAI API key' },
  { kind: 'cursor', label: 'Cursor', hint: 'Cursor API key' },
  { kind: 'claude', label: 'Claude', hint: 'Anthropic API key' },
]

function TestResult({ result }: { result: ProviderTestResult }) {
  if (result.stored_only || result.error?.code === 'stored_only') {
    return <p className="connect-hint" role="status">
      {result.error?.message ?? 'This key is stored only.'}
    </p>
  }
  if (result.ok) {
    return <p className="setup-ok" role="status">
      ✓ Key works{result.model ? ' · ' + result.model : ''}
      {result.latency_ms != null ? ' · ' + result.latency_ms + ' ms' : ''}
    </p>
  }
  return <p className="setup-error" role="alert">
    ✗ {result.error?.message ?? 'Test failed.'}
    {result.error?.code ? ' (' + result.error.code +
      (result.error.http_status != null ? ' · HTTP ' + result.error.http_status : '') + ')' : ''}
  </p>
}

function KeyCard({ kind, label, hint, keyUrl, steps, recommended, connection, storedOnly, disabled, onSaved }: {
  kind: ProviderKind; label: string; hint: string
  keyUrl?: string; steps?: string[]; recommended?: boolean
  connection?: ProviderConnection; storedOnly?: boolean; disabled?: boolean
  onSaved: () => void
}) {
  const [key, setKey] = useState('')
  const [busy, setBusy] = useState(false)
  const [testing, setTesting] = useState(false)
  const [result, setResult] = useState<ProviderTestResult | null>(null)
  const [error, setError] = useState('')
  async function runTest(id: number) {
    setTesting(true); setResult(null); setError('')
    try { setResult(await api.testProviderConnection(id)) }
    catch (e) { setError(e instanceof Error ? e.message : 'Test failed.') }
    finally { setTesting(false) }
  }
  async function save() {
    if (!key.trim() || busy) return
    setBusy(true); setError(''); setResult(null)
    try {
      const saved = await api.saveProviderConnection({ kind, api_key: key.trim() })
      setKey(''); onSaved()
      // Auto-test right after save so the user sees whether the key works.
      await runTest(saved.id)
    } catch (e) { setError(e instanceof Error ? e.message : 'Could not save key.') }
    finally { setBusy(false) }
  }
  async function remove() {
    if (!connection || busy || !window.confirm(`Remove the saved ${label} key?`)) return
    setBusy(true); setError(''); setResult(null)
    try { await api.deleteProviderConnection(connection.id); onSaved() }
    catch (e) { setError(e instanceof Error ? e.message : 'Could not remove.') }
    finally { setBusy(false) }
  }
  return <div className="connect-card">
    <div className="connect-card-head">
      <strong><span>{label}</span>{recommended && <span className="connect-badge connect-recommended">Recommended</span>}</strong>
      {connection?.key_unreadable
        ? <span className="connect-badge" data-status="error">Key unreadable — paste again</span>
        : connection?.has_key
          ? <span className="connect-badge">Connected · {connection.key_hint}</span>
          : <span className="connect-hint">{hint}</span>}
    </div>
    {keyUrl && <p className="connect-get-key">
      <a href={keyUrl} target="_blank" rel="noopener noreferrer">
        Get a free {label} key <span aria-hidden="true">↗</span>
      </a>
      <span className="connect-hint"> Opens {label} in a new tab — free tier, no card needed to start.</span>
    </p>}
    {steps && !connection?.has_key && <ol className="connect-steps">
      {steps.map(step => <li key={step}>{step}</li>)}
    </ol>}
    {storedOnly && <p className="connect-hint">Stored only — Hivora never uses this key, it just saves it for you.</p>}
    <div className="connect-row">
      <input type="password" value={key} autoComplete="off" spellCheck={false} disabled={disabled}
        placeholder={connection?.has_key ? 'Paste a new key to replace' : 'Paste API key'}
        aria-label={label + ' API key'} onChange={e => setKey(e.target.value)}
        onKeyDown={e => { if (e.key === 'Enter') void save() }} />
      <button type="button" disabled={!key.trim() || busy || disabled} onClick={() => void save()}>
        {busy ? 'Saving…' : connection?.has_key ? 'Replace' : 'Connect'}
      </button>
      {connection?.has_key && <button type="button" className="setup-primary" disabled={testing || busy}
        aria-label={'Test ' + label + ' key'}
        onClick={() => void runTest(connection.id)}>
        {testing ? 'Testing…' : 'Test key'}
      </button>}
      {connection?.has_key && <button type="button" className="connect-remove" disabled={busy} onClick={() => void remove()}>Remove</button>}
    </div>
    {testing && <Skeleton label="Testing key" shape="line" />}
    {result && <TestResult result={result} />}
    {error && <p className="setup-error" role="alert">{error}</p>}
  </div>
}

export function ConnectPanel() {
  const [connections, setConnections] = useState<ProviderConnection[] | null>(null)
  const [error, setError] = useState('')
  const [showCustom, setShowCustom] = useState(false)
  const [custom, setCustom] = useState({ name: '', base_url: '', model: '', api_key: '' })
  const [busy, setBusy] = useState(false)

  const [customResults, setCustomResults] = useState<Record<number, ProviderTestResult>>({})
  const [customBusy, setCustomBusy] = useState<number | null>(null)
  async function reload() {
    try { setConnections(await api.providerConnections()); setError('') }
    catch (e) { setError(e instanceof Error ? e.message : 'Could not load connections.') }
  }
  useEffect(() => { void reload() }, [])
  const byKind = (kind: ProviderKind) => connections?.find(c => c.kind === kind)
  const customs = (connections ?? []).filter(c => c.kind === 'custom')
  const loading = connections === null

  async function addCustom() {
    if (busy) return
    setBusy(true); setError('')
    try {
      const saved = await api.saveProviderConnection({ kind: 'custom', ...custom })
      setCustom({ name: '', base_url: '', model: '', api_key: '' })
      setShowCustom(false); await reload()
      const testResult = await api.testProviderConnection(saved.id)
      setCustomResults(prev => ({ ...prev, [saved.id]: testResult }))
    } catch (e) { setError(e instanceof Error ? e.message : 'Could not add provider.') }
    finally { setBusy(false) }
  }

  return <div className="connect-panel">
    <h3>Free providers</h3>
    <p className="setup-sub">
      Hivora is free to use with your own free AI provider key — runs use your
      key, so add one before your first run. <strong>OpenRouter is the
      recommended starting point</strong> (one free key, many free models).
      Keys are encrypted on the server and never shown back in full. A key is
      tested automatically when saved; use <strong>Test key</strong> anytime after that.
    </p>
    {loading && !error && <Skeleton label="Loading saved connections" shape="card" />}
    {!loading && FREE_PROVIDERS.map(p => <KeyCard key={p.kind} {...p} connection={byKind(p.kind)} disabled={loading} onSaved={() => void reload()} />)}

    <button type="button" className="setup-ghost" onClick={() => setShowCustom(v => !v)}>
      <Icon name="plus" size={15} /> Add provider
    </button>
    {showCustom && <div className="connect-card">
      <div className="setup-grid">
        <label>Name<input value={custom.name} onChange={e => setCustom({ ...custom, name: e.target.value })} placeholder="My provider" /></label>
        <label>Base URL<input value={custom.base_url} onChange={e => setCustom({ ...custom, base_url: e.target.value })} placeholder="https://api.example.com/v1" /></label>
        <label>Model<input value={custom.model} onChange={e => setCustom({ ...custom, model: e.target.value })} placeholder="model-id" /></label>
        <label>API key<input type="password" value={custom.api_key} autoComplete="off" onChange={e => setCustom({ ...custom, api_key: e.target.value })} placeholder="Paste API key" /></label>
      </div>
      <p className="connect-hint">Custom providers are stored only — Hivora does not call them.</p>
      <div className="connect-row">
        <button type="button" className="setup-primary" disabled={busy || !custom.name.trim() || !custom.base_url.trim()} onClick={() => void addCustom()}>
          {busy ? 'Adding…' : 'Add custom provider'}
        </button>
        <button type="button" className="setup-ghost" disabled={busy}
          onClick={() => { setShowCustom(false); setCustom({ name: '', base_url: '', model: '', api_key: '' }) }}>
          Cancel
        </button>
      </div>
    </div>}
    {customs.map(c => <div className="connect-card" key={c.id}>
      <div className="connect-card-head"><strong>{c.name || 'Custom'}</strong>
        <span className="connect-badge">{c.has_key ? 'Connected · ' + c.key_hint : 'No key'}</span></div>
      <p className="connect-hint">{c.base_url}{c.model ? ' · ' + c.model : ''} · Stored only</p>
      <div className="connect-row">
        <button type="button" className="setup-primary" disabled={customBusy === c.id}
          aria-label={'Test ' + (c.name || 'custom') + ' key'}
          onClick={() => void (async () => {
            setCustomBusy(c.id); setError('')
            try {
              const result = await api.testProviderConnection(c.id)
              setCustomResults(prev => ({ ...prev, [c.id]: result }))
            } catch (e) { setError(e instanceof Error ? e.message : 'Test failed.') }
            finally { setCustomBusy(null) }
          })()}>
          {customBusy === c.id ? 'Testing…' : 'Test key'}
        </button>
        <button type="button" className="connect-remove" disabled={customBusy === c.id}
          onClick={() => void (async () => {
            setCustomBusy(c.id); setError('')
            try { if (window.confirm('Remove this custom provider?')) { await api.deleteProviderConnection(c.id); await reload() } }
            catch (e) { setError(e instanceof Error ? e.message : 'Could not remove.') }
            finally { setCustomBusy(null) }
          })()}>Remove</button>
      </div>
      {customResults[c.id] && <TestResult result={customResults[c.id]} />}
    </div>)}

    <h3>Coding tools</h3>
    <p className="setup-sub">Stored only — Hivora never uses these keys, it just saves them for you.</p>
    {!loading && CODING_TOOLS.map(p => <KeyCard key={p.kind} {...p} storedOnly connection={byKind(p.kind)} disabled={loading} onSaved={() => void reload()} />)}
    {error && <p className="setup-error" role="alert">{error}</p>}
  </div>
}

/* ---------- Connectors / plugins / MCP ---------- */
export function ConnectorsPanel() {
  const [connectors, setConnectors] = useState<Connector[] | null>(null)
  const [error, setError] = useState('')
  const [busyId, setBusyId] = useState<number | null>(null)
  const [form, setForm] = useState({ name: '', kind: 'mcp' as 'mcp' | 'plugin', transport: 'http' as 'http' | 'stdio', url: '', command: '', args: '' })

  async function reload() {
    try { setConnectors(await api.connectors()); setError('') }
    catch (e) { setError(e instanceof Error ? e.message : 'Could not load connectors.') }
  }
  useEffect(() => { void reload() }, [])

  async function add() {
    setError('')
    try {
      await api.createConnector({
        name: form.name.trim(), kind: form.kind, transport: form.transport,
        url: form.transport === 'http' ? form.url.trim() : '',
        command: form.transport === 'stdio' ? form.command.trim() : '',
        args: form.args.trim() ? form.args.trim().split(/\s+/) : [],
      })
      setForm({ name: '', kind: 'mcp', transport: 'http', url: '', command: '', args: '' })
      void reload()
    } catch (e) { setError(e instanceof Error ? e.message : 'Could not add connector.') }
  }
  async function act(id: number, run: () => Promise<unknown>) {
    setBusyId(id)
    try { await run(); await reload() }
    catch (e) { setError(e instanceof Error ? e.message : 'Action failed.') }
    finally { setBusyId(null) }
  }

  return <div className="connect-panel">
    <h3>Plugins &amp; MCP servers</h3>
    <p className="setup-sub">
      Configuration only — agents do not use connector tools yet. HTTP MCP
      servers can be tested live (initialize + tools list). Stdio servers are
      stored as configuration only — Hivora does not run local commands on the server.
    </p>
    {(connectors ?? []).map(c => <div className="connect-card" key={c.id}>
      <div className="connect-card-head">
        <strong>{c.name}</strong>
        <span className="connect-badge" data-status={c.status}>
          {c.status === 'ok' ? `Reachable${c.tools_count != null ? ' · ' + c.tools_count + ' tools' : ''}`
            : c.status === 'error' ? 'Error'
            : c.status === 'stored' ? 'Stored only' : 'Not tested'}
        </span>
      </div>
      <p className="connect-hint">{c.kind === 'mcp' ? 'MCP' : 'Plugin'} · {c.transport === 'http' ? c.url : c.command + (c.args.length ? ' ' + c.args.join(' ') : '')}</p>
      {busyId === c.id && <Skeleton label="Checking connector" shape="line" />}
      {c.last_error && <p className={c.status === 'error' ? 'setup-error' : 'connect-hint'}>{c.last_error}</p>}
      <div className="connect-row">
        <button type="button" disabled={busyId === c.id} onClick={() => void act(c.id, () => api.testConnector(c.id))}>
          {busyId === c.id ? 'Testing…' : 'Test'}
        </button>
        <button type="button" disabled={busyId === c.id}
          onClick={() => void act(c.id, () => api.updateConnector(c.id, { enabled: !c.enabled }))}>
          {c.enabled ? 'Disable' : 'Enable'}
        </button>
        <button type="button" className="connect-remove" disabled={busyId === c.id}
          onClick={() => { if (window.confirm('Delete this connector?')) void act(c.id, () => api.deleteConnector(c.id)) }}>Delete</button>
      </div>
    </div>)}
    {connectors === null && !error && <Skeleton label="Loading connectors" rows={2} />}
    {connectors !== null && connectors.length === 0 && <p className="setup-sub">No connectors yet. Add your first MCP server below.</p>}

    <div className="connect-card">
      <strong>Add connector</strong>
      <div className="setup-grid">
        <label>Name<input value={form.name} onChange={e => setForm({ ...form, name: e.target.value })} placeholder="Docs MCP" /></label>
        <label>Type
          <select value={form.kind} onChange={e => setForm({ ...form, kind: e.target.value as 'mcp' | 'plugin' })}>
            <option value="mcp">MCP server</option><option value="plugin">Plugin</option>
          </select></label>
        <label>Transport
          <select value={form.transport} onChange={e => setForm({ ...form, transport: e.target.value as 'http' | 'stdio' })}>
            <option value="http">HTTP</option><option value="stdio">Stdio (local command)</option>
          </select></label>
        {form.transport === 'http'
          ? <label>URL<input value={form.url} onChange={e => setForm({ ...form, url: e.target.value })} placeholder="https://…/mcp" /></label>
          : <>
            <label>Command<input value={form.command} onChange={e => setForm({ ...form, command: e.target.value })} placeholder="npx" /></label>
            <label>Args<input value={form.args} onChange={e => setForm({ ...form, args: e.target.value })} placeholder="-y some-mcp-server" /></label>
          </>}
      </div>
      <button type="button" className="setup-primary" disabled={!form.name.trim()} onClick={() => void add()}>Add connector</button>
    </div>
    {error && <p className="setup-error" role="alert">{error}</p>}
  </div>
}

/* ---------- Onboarding wizard ---------- */
const USE_CASES = ['Coding', 'Content', 'Business', 'Study', 'Automation', 'Research']
const WORK_TYPES = ['Student', 'Developer', 'Founder', 'Creator', 'Team', 'Other']

export function OnboardingWizard({ profile, onDone }: {
  profile: UserProfile; onDone: (p: UserProfile) => void
}) {
  const [step, setStep] = useState(0)
  const [name, setName] = useState(profile.display_name)
  const savedUseCase = profile.answers?.use_case
  const [useCase, setUseCase] = useState<string[]>(
    Array.isArray(savedUseCase) ? savedUseCase : savedUseCase ? [savedUseCase] : [])
  const [workType, setWorkType] = useState(
    typeof profile.answers?.work_type === 'string' ? profile.answers.work_type : '')
  const [goal, setGoal] = useState(
    typeof profile.answers?.goal === 'string' ? profile.answers.goal : '')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function save(patch: Partial<UserProfile>) {
    setBusy(true); setError('')
    try { return await api.updateProfile(patch) }
    catch (e) { setError(e instanceof Error ? e.message : 'Could not save.'); return null }
    finally { setBusy(false) }
  }
  async function finish() {
    const saved = await save({
      display_name: name.trim(),
      answers: { ...profile.answers, use_case: useCase, work_type: workType, goal: goal.trim() },
      onboarding_completed: true,
    })
    if (saved) onDone(saved)
  }
  async function skipAll() {
    const saved = await save({ onboarding_completed: true })
    if (saved) onDone(saved)
  }
  const toggle = (value: string) =>
    setUseCase(prev => prev.includes(value) ? prev.filter(v => v !== value) : [...prev, value])

  return <main className="setup-page" aria-label="Hivora setup">
    <section className="setup-card">
      <div className="setup-brand"><BrandMark /><span>Hivora setup</span>
        <span className="setup-steps">Step {step + 1} of 3</span></div>

      {step === 0 && <>
        <h1>What should we call you?</h1>
        <p className="setup-sub">Your name or username inside Hivora.</p>
        <input className="setup-input" value={name} maxLength={80} autoFocus
          placeholder="Your name" aria-label="Your name"
          onChange={e => setName(e.target.value)}
          onKeyDown={e => { if (e.key === 'Enter' && name.trim()) setStep(1) }} />
        <div className="setup-actions">
          <button type="button" className="setup-ghost" onClick={() => setStep(1)}>Skip</button>
          <button type="button" className="setup-primary" disabled={!name.trim()} onClick={() => setStep(1)}>Continue</button>
        </div>
      </>}

      {step === 1 && <>
        <h1>Make Hivora yours</h1>
        <p className="setup-sub">A few quick answers so the workspace fits how you work. All optional.</p>
        <p className="setup-label">What will you use Hivora for?</p>
        <div className="setup-chips">
          {USE_CASES.map(u => <button key={u} type="button" aria-pressed={useCase.includes(u)}
            data-active={useCase.includes(u)} onClick={() => toggle(u)}>{u}</button>)}
        </div>
        <p className="setup-label">You are a…</p>
        <div className="setup-chips">
          {WORK_TYPES.map(w => <button key={w} type="button" aria-pressed={workType === w}
            data-active={workType === w} onClick={() => setWorkType(workType === w ? '' : w)}>{w}</button>)}
        </div>
        <p className="setup-label">One goal for your agents (optional)</p>
        <input className="setup-input" value={goal} maxLength={200} title={goal}
          placeholder="e.g. Daily content + coding help" aria-label="Your goal"
          onChange={e => setGoal(e.target.value)} />
        <div className="setup-actions">
          <button type="button" className="setup-ghost" onClick={() => setStep(0)}>Back</button>
          <button type="button" className="setup-primary" onClick={() => setStep(2)}>Continue</button>
        </div>
      </>}

      {step === 2 && <>
        <h1>Connect a provider</h1>
        <p className="setup-sub">
          Hivora is free to use with your own free AI provider key. Add one
          now — a key is required before your first run, and free keys take
          about a minute to create. <strong>OpenRouter is recommended</strong> to
          start; Gemini and Groq work too. You can skip and connect later
          from Connectors, but runs will not start until a key is connected.
        </p>
        <div className="setup-scroll"><ConnectPanel /></div>
        <div className="setup-actions">
          <button type="button" className="setup-ghost" onClick={() => setStep(1)}>Back</button>
          <button type="button" className="setup-primary" disabled={busy} onClick={() => void finish()}>
            {busy ? 'Saving…' : 'Finish setup'}
          </button>
        </div>
      </>}

      {error && <p className="setup-error" role="alert">{error}</p>}
      <button type="button" className="setup-skip" disabled={busy} onClick={() => void skipAll()}>
        Skip setup for now
      </button>
    </section>
  </main>
}

/* ---------- Guided tour ---------- */
function tourSteps(isOwner: boolean): { view: WorkspaceView; title: string; text: string }[] {
  return [
    { view: 'chat', title: 'Chat', text: 'Describe the work in plain words — Hivora creates the automation.' },
    { view: 'automations', title: 'Automations', text: 'Saved workflows you can run now or schedule daily / hourly.' },
    {
      view: 'agents', title: 'Agents',
      text: isOwner
        ? 'Your specialist team. Enable, edit or add agents here.'
        : 'Your specialist team. Browse the built-in agents here and pick them in a goal or automation.',
    },
    {
      view: 'connectors', title: 'Connectors',
      text: 'Add your free provider key here — you need one before your first run — plus coding tools, plugins and MCP servers.',
    },
    { view: 'workflow', title: 'Workflow', text: 'Watch agents work on the canvas, then read the run summary.' },
  ]
}

export function Tour({ isOwner = false, onView, onDone }: {
  isOwner?: boolean
  onView: (v: WorkspaceView) => void; onDone: () => void
}) {
  const TOUR = tourSteps(isOwner)
  const [index, setIndex] = useState(0)
  const step = TOUR[index]
  useEffect(() => { onView(step.view) }, [index]) // eslint-disable-line react-hooks/exhaustive-deps
  return <div className="tour-card" role="dialog" aria-label="Hivora tour">
    <p className="tour-count">Step {index + 1} of {TOUR.length}</p>
    <h2>{step.title}</h2>
    <p>{step.text}</p>
    <div className="tour-actions">
      <button type="button" className="setup-ghost" onClick={onDone}>Skip tour</button>
      {index > 0 && <button type="button" className="setup-ghost" onClick={() => setIndex(index - 1)}>Back</button>}
      <button type="button" className="setup-primary"
        onClick={() => index + 1 < TOUR.length ? setIndex(index + 1) : onDone()}>
        {index + 1 < TOUR.length ? 'Next' : 'Done'}
      </button>
    </div>
  </div>
}
