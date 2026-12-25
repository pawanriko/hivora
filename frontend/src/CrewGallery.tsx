import { useEffect, useRef, useState } from 'react'
import { api } from './api'
import { Icon } from './Icon'
import { Skeleton } from './Skeleton'
import type { Agent, Automation, CrewTemplate } from './types'
import './crews.css'

const icons: Record<string, string> = {
  'blog-writer': 'file-text', research: 'search', 'code-review': 'code',
  'social-media': 'message-circle', 'study-notes': 'graduation-cap',
}

export function CrewGallery({ agents, onClose, onClone }: {
  agents: Agent[]
  onClose: () => void
  onClone: (item: Automation) => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [crews, setCrews] = useState<CrewTemplate[] | null>(null)
  const [attempt, setAttempt] = useState(0)
  const [error, setError] = useState('')
  const [pending, setPending] = useState('')
  const [failed, setFailed] = useState('')
  // An ambiguous network failure may have saved the copy. Keep its key for retry.
  const keys = useRef(new Map<string, string>())
  const agentName = (slug: string) => agents.find(agent => agent.slug === slug)?.name ?? slug

  useEffect(() => {
    const element = dialog.current!
    element.showModal()
    return () => element.close()
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    setError('')
    api.templates(controller.signal).then(items => {
      if (!controller.signal.aborted) setCrews(items)
    }).catch(err => {
      if (!controller.signal.aborted) setError(err.message)
    })
    return () => controller.abort()
  }, [attempt])

  async function clone(crew: CrewTemplate) {
    if (pending || crew.unavailable.length) return
    setPending(crew.slug)
    setError('')
    setFailed('')
    try {
      const key = keys.current.get(crew.slug) ?? crypto.randomUUID()
      keys.current.set(crew.slug, key)
      const item = await api.cloneTemplate(crew.slug, key)
      onClone(item)
    } catch (err) {
      setFailed(crew.slug)
      setError(err instanceof Error ? err.message : 'Could not copy this crew. Try again.')
    } finally { setPending('') }
  }

  return <dialog className="crew-gallery" ref={dialog} aria-labelledby="crew-title"
    onCancel={event => { event.preventDefault(); if (!pending) onClose() }}>
    <header>
      <div>
        <h2 id="crew-title">Crew templates</h2>
        <p>Clone a workflow to your automations. Edit its goal before running it. Each copy starts in manual mode.</p>
      </div>
      <button type="button" aria-label="Close templates" onClick={onClose} disabled={!!pending}>
        <Icon name="x" />
      </button>
    </header>
    {!crews && (error ? <div className="crew-retry">
      <p role="alert">{error}</p>
      <button type="button" onClick={() => setAttempt(value => value + 1)}>Retry</button>
    </div> : <Skeleton label="Loading templates" />)}
    {crews?.length === 0 && <p>No templates are available yet.</p>}
    <div className="crew-grid">
      {crews?.map(crew => <article key={crew.slug}>
        <h3><Icon name={icons[crew.slug] ?? 'workflow'} size={21} /> {crew.name}</h3>
        <p>{crew.description}</p>
        <ol aria-label="Steps">
          {crew.steps.map(slug => <li key={slug}>{agentName(slug)}</li>)}
        </ol>
        <details>
          <summary>Example goal</summary>
          <p>{crew.goal}</p>
        </details>
        {crew.unavailable.length > 0 && <p className="crew-disabled">
          Requires unavailable agents · {crew.unavailable.map(agentName).join(', ')}
        </p>}
        {failed === crew.slug && <p role="alert">{error}</p>}
        <button type="button" aria-label={'Clone ' + crew.name} disabled={!!pending || !!crew.unavailable.length}
          onClick={() => void clone(crew)}>
          <Icon name="copy" size={16} />
          {pending === crew.slug ? 'Cloning…' : failed === crew.slug ? 'Retry clone' : 'Clone crew'}
        </button>
      </article>)}
    </div>
  </dialog>
}
