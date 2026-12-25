import { Skeleton } from './Skeleton'
import { useEffect, useState } from 'react'
import { api } from './api'
import './webhook.css'

type Change = 'POST' | 'DELETE'

function CopyField({ label, value }: { label: string; value: string }) {
  const [status, setStatus] = useState('')
  return <div className="hook-copy">
    <label>{label}
      <input readOnly value={value} spellCheck={false} autoComplete="off" onFocus={e => e.target.select()} />
    </label>
    <button type="button" aria-label={'Copy ' + label} onClick={async () => {
      try {
        await navigator.clipboard.writeText(value)
        setStatus('Copied')
      } catch { setStatus('Select and copy the field above.') }
    }}>Copy</button>
    {status && <span role="status">{status}</span>}
  </div>
}

function HookSettings({ id, enabled }: { id: number; enabled: boolean }) {
  const [hook, setHook] = useState<Awaited<ReturnType<typeof api.webhook>>>()
  const [change, setChange] = useState<Change | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    api.webhook(id, 'GET', controller.signal).then(setHook).catch(err => {
      if (!controller.signal.aborted) setError(err.message)
    })
    return () => controller.abort()
  }, [id, attempt])

  async function save(method: Change) {
    if (busy) return
    setBusy(true)
    setError('')
    try {
      setHook(await api.webhook(id, method))
      setChange(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not update this webhook.')
    } finally { setBusy(false) }
  }

  return <div className="hook-settings">
    <p>Send a POST request to run this automation. Anyone with the URL and token can start runs using your quota.</p>
    {!enabled && <p>Enable this automation to accept requests.</p>}
    {error && <p role="alert">{error}</p>}
    {hook === undefined ? error
      ? <button type="button" onClick={() => { setError(''); setAttempt(value => value + 1) }}>Try again</button>
      : <Skeleton label="Checking webhook" shape="line" />
      : hook === null ? <button type="button" disabled={busy} onClick={() => void save('POST')}>Create webhook</button>
      : <>
        <CopyField label="Webhook URL" value={hook.url} />
        <p>Use the <code>Authorization</code> header with <code>Bearer</code>, a space, and your token. Send an empty JSON object.</p>
        {hook.token && <div className="hook-secret">
          <strong>Save this token now. It appears only once.</strong>
          <CopyField key={hook.token} label="Webhook token" value={hook.token} />
          <button type="button" onClick={() => setHook({ ...hook, token: '' })}>Hide token</button>
        </div>}
        {change ? <>
          <span>This immediately invalidates the current token.</span>
          <div>
            <button type="button" className="hook-danger" disabled={busy} onClick={() => void save(change)}>
              {change === 'POST' ? 'Confirm rotation' : 'Confirm removal'}
            </button>
            <button type="button" disabled={busy} onClick={() => setChange(null)}>Cancel</button>
          </div>
        </> : <div>
          <button type="button" onClick={() => setChange('POST')}>Rotate token</button>
          <button type="button" className="hook-danger" onClick={() => setChange('DELETE')}>Remove webhook</button>
        </div>}
      </>}
  </div>
}

export function Webhook({ id, enabled }: { id: number; enabled: boolean }) {
  const [open, setOpen] = useState(false)
  return <div className="hook">
    <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}>
      Webhook <span aria-hidden="true">{open ? '−' : '+'}</span>
    </button>
    {open && <HookSettings id={id} enabled={enabled} />}
  </div>
}
