import { Skeleton } from './Skeleton'
import { useEffect, useRef, useState } from 'react'
import { api } from './api'
import { Icon } from './Icon'
import { tokenCount, totalTokens } from './usage'
import type { AuditEntry, ProviderChoice, ProviderConnection, ProviderResult } from './types'
import './operations.css'

function relativeTime(value: string) {
  const then = Date.parse(value)
  if (!Number.isFinite(then)) return value
  const seconds = Math.max(0, Math.round((Date.now() - then) / 1000))
  if (seconds < 60) return 'just now'
  const minutes = Math.round(seconds / 60)
  if (minutes < 60) return minutes + (minutes === 1 ? ' minute ago' : ' minutes ago')
  const hours = Math.round(minutes / 60)
  if (hours < 24) return hours + (hours === 1 ? ' hour ago' : ' hours ago')
  const days = Math.round(hours / 24)
  if (days < 30) return days + (days === 1 ? ' day ago' : ' days ago')
  return new Date(then).toLocaleDateString(undefined, {
    month: 'short', day: 'numeric', year: 'numeric',
  })
}

function problem(error: unknown) {
  return error instanceof Error ? error.message : 'Request failed. Check your connection and try again.'
}

export function Providers() {
  const [provider, setProvider] = useState<ProviderChoice>('auto')
  const [result, setResult] = useState<ProviderResult | null>(null)
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)
  const current = useRef<AbortController | null>(null)
  const [connections, setConnections] = useState<ProviderConnection[] | null>(null)
  useEffect(() => () => current.current?.abort(), [])
  useEffect(() => {
    api.providerConnections().then(setConnections).catch(err => { setConnections([]); setError(problem(err)) })
  }, [])
  const connectedKinds = (connections ?? []).filter(c => c.has_key && c.enabled && ['groq', 'openrouter', 'gemini'].includes(c.kind)).map(c => c.kind)

  async function test() {
    if (current.current) return
    const controller = new AbortController()
    current.current = controller
    setPending(true)
    setResult(null)
    setError('')
    try {
      const response = await api.smoke(provider, controller.signal)
      if (!controller.signal.aborted) setResult(response)
    } catch (err) {
      if (!controller.signal.aborted) setError(problem(err))
    } finally {
      current.current = null
      if (!controller.signal.aborted) setPending(false)
    }
  }

  return <section className="ops-view" aria-label="Provider check">
    <div className="ops-card">
      <h2>Test a connection</h2>
      <p>Send a short test prompt using your own saved key from the Connectors page. This uses a little of that provider’s quota.</p>
      {connections === null ? <Skeleton label="Loading providers" shape="line" /> : <p>{connectedKinds.length
        ? 'Your connected providers: ' + connectedKinds.join(', ') + '. “Auto” picks the first connected one.'
        : 'No provider connected yet — add a free key on the Connectors page, then test it here.'}</p>}
      <div className="ops-controls">
        <label>Provider
          <select disabled={pending} value={provider} onChange={e => {
            setProvider(e.target.value as ProviderChoice)
            setResult(null)
            setError('')
          }}>
            <option value="auto">Auto</option>
            <option value="openrouter">OpenRouter{connectedKinds.includes('openrouter') ? ' (connected)' : ''}</option>
            <option value="gemini">Gemini{connectedKinds.includes('gemini') ? ' (connected)' : ''}</option>
            <option value="groq">Groq{connectedKinds.includes('groq') ? ' (connected)' : ''}</option>
          </select>
        </label>
        <button type="button" onClick={test} disabled={pending}>
          <Icon name="activity" size={16} />{pending ? 'Testing…' : 'Test provider'}
        </button>
      </div>
      {error && <p role="alert">{error}</p>}
      {pending && <Skeleton label="Testing provider" rows={2} />}
      {result && <div className="ops-result" role={result.ok ? 'status' : 'alert'}>
        <h3><Icon name={result.ok ? 'check-circle' : 'alert-circle'} size={17} />
          {result.ok ? 'Connection verified' : 'Connection failed'}
        </h3>
        {result.error && <p>{result.error.message} ({result.error.code}
          {result.error.http_status != null && ` · HTTP ${result.error.http_status}`})</p>}
        <dl>
          <dt>Provider</dt><dd>{result.provider || 'not reported'}</dd>
          <dt>Model</dt><dd>{result.model || 'not reported'}</dd>
          <dt>Latency</dt><dd>{result.latency_ms == null ? 'not reported' : result.latency_ms + ' ms'}</dd>
          <dt>Prompt tokens</dt><dd>{tokenCount(result.prompt_tokens)}</dd>
          <dt>Completion tokens</dt><dd>{tokenCount(result.completion_tokens)}</dd>
          <dt>Total tokens</dt><dd>{totalTokens(result)}</dd>
        </dl>
      </div>}
    </div>
  </section>
}

export function Audit() {
  const [entries, setEntries] = useState<AuditEntry[]>([])
  const [pending, setPending] = useState(true)
  const [error, setError] = useState('')
  const [more, setMore] = useState(false)
  const [page, setPage] = useState({ offset: 0 })

  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    setPending(true)
    setError('')
    void api.audit(page.offset, signal).then(items => {
      if (signal.aborted) return
      setEntries(previous => {
        if (!page.offset) return items
        const known = new Set(previous.map(item => item.id))
        return [...previous, ...items.filter(item => !known.has(item.id))]
      })
      setMore(items.length === 50)
    }).catch(err => {
      if (!signal.aborted) setError(problem(err))
    }).finally(() => {
      if (!signal.aborted) setPending(false)
    })
    return () => controller.abort()
  }, [page])

  return <section className="ops-view" aria-label="Audit log" aria-busy={pending}>
    <div className="ops-audit">
      <header><h2>Recent activity</h2>
        <button type="button" onClick={() => setPage({ offset: 0 })} disabled={pending}>
          <Icon name="refresh-cw" size={14} /> Refresh
        </button>
      </header>
      {error && <p role="alert">{error}</p>}
      {!entries.length && !pending && !error && <p>No activity recorded yet.</p>}
      {entries.map(item => <details key={item.id}>
        <summary>
          <span>#{item.id}</span>
          <strong>{item.event}</strong>
          <time dateTime={item.created_at} title={new Date(item.created_at).toLocaleString()}>{relativeTime(item.created_at)}</time>
          <Icon name="chevron-down" size={15} />
        </summary>
        <pre>{JSON.stringify(item.details, null, 2)}</pre>
      </details>)}
      {pending && <Skeleton label="Loading activity" />}
      {more && !pending && <button type="button" onClick={() => setPage({ offset: error ? page.offset : page.offset + 50 })}>
        {error ? 'Retry' : 'Load more'}
      </button>}
    </div>
  </section>
}
