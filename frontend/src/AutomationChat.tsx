import { Skeleton } from './Skeleton'
import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from 'react'
import { api } from './api'
import { Icon } from './Icon'
import type { Automation, AutomationChatReply } from './types'
import './chat.css'

interface Message {
  id: number
  role: 'user' | 'assistant'
  text: string
  reply?: AutomationChatReply
  error?: boolean
}

const suggestions = [
  'Summarize my research notes daily with Researcher',
  'Create weekly database study notes with Exam Coach',
  'Create a daily automation to plan my study topics',
]

let nextId = 1

export function AutomationChat({ onOpenAutomations }: { onOpenAutomations: () => void }) {
  const [messages, setMessages] = useState<Message[]>([{
    id: nextId++,
    role: 'assistant',
    text: 'Describe a task and how often it should run. You can change the schedule, add agents, or pause an automation here.',
  }])
  const [draft, setDraft] = useState('')
  const [busy, setBusy] = useState(false)
  const [contextId, setContextId] = useState<number | null>(null)
  const [loading, setLoading] = useState(true)
  const [known, setKnown] = useState<Automation[]>([])
  const scrollRef = useRef<HTMLDivElement>(null)
  const idempotencyKeys = useRef(new Map<string, string>())

  async function reloadKnown() {
    try { setKnown(await api.automations()) } catch { /* Selector is optional. */ }
    finally { setLoading(false) }
  }
  useEffect(() => { void reloadKnown() }, [])
  useEffect(() => {
    const node = scrollRef.current
    if (node) node.scrollTop = node.scrollHeight
  }, [messages, busy])

  const context = known.find(item => item.id === contextId) ?? null

  async function send(text: string) {
    const message = text.trim()
    if (!message || busy) return
    setBusy(true)
    setDraft('')
    setMessages(current => [...current, { id: nextId++, role: 'user', text: message }])
    // Same message retried (e.g. after a timeout) reuses its key, so the
    // server returns the already-created automation instead of a duplicate.
    const keyFor = contextId + ':' + message
    if (!idempotencyKeys.current.has(keyFor)) {
      idempotencyKeys.current.set(keyFor,
        (crypto.randomUUID?.() ?? String(Date.now()) + '-' + Math.random()).replace(/[^A-Za-z0-9_-]/g, ''))
    }
    try {
      const reply = await api.automationChat(message, contextId, idempotencyKeys.current.get(keyFor))
      if (reply.automation) {
        setContextId(reply.automation.id)
        setKnown(current => [
          reply.automation as Automation,
          ...current.filter(item => item.id !== reply.automation?.id),
        ])
      }
      setMessages(current => [...current, {
        id: nextId++, role: 'assistant', text: reply.reply, reply,
      }])
    } catch (err) {
      setMessages(current => [...current, {
        id: nextId++,
        role: 'assistant',
        error: true,
        text: err instanceof Error ? err.message : 'Chat request failed.',
      }])
    } finally {
      setBusy(false)
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    void send(draft)
  }
  function keydown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault()
      void send(draft)
    }
  }
  function pickContext(value: string) {
    const id = value === '' ? null : Number(value)
    setContextId(id)
    const picked = known.find(item => item.id === id)
    setMessages(current => [...current, {
      id: nextId++,
      role: 'assistant',
      text: picked
        ? `What would you like to change in “${picked.name}”? Try “run weekly” or “add Researcher”.`
        : 'What should your new automation do?',
    }])
  }

  return <section className="chat-view" aria-label="Automation chat">
    <div className="chat-toolbar">
      <label>
        <span>Editing</span>
        {loading ? <Skeleton label="Loading chat automations" shape="line" /> : <select aria-label="Automation to edit" value={contextId ?? ''}
          onChange={event => pickContext(event.target.value)} disabled={busy}>
          <option value="">New automation</option>
          {known.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
        </select>}
      </label>
      {context && <span className="chat-context" title={context.goal}>
        {context.trigger}{context.run_time ? ' · ' + context.run_time + ' IST' : ''} · {context.enabled ? 'enabled' : 'disabled'}
        {context.steps.length ? ' · ' + context.steps.join(', ') : ''}
      </span>}
      <button type="button" className="chat-clear" disabled={busy}
        onClick={() => {
          setContextId(null)
          setMessages([{
            id: nextId++, role: 'assistant',
            text: 'What should your new automation do?',
          }])
        }}>
        New chat
      </button>
    </div>

    <div className="chat-scroll" ref={scrollRef} aria-live="polite">
      {messages.map(message => <div key={message.id} className="chat-row" data-role={message.role}>
        <div className="chat-bubble" data-error={message.error || undefined}>
          <p>{message.text}</p>
          {message.reply && <div className="chat-meta">
            <span className="chat-mode" data-mode={message.reply.mode}>
              {message.reply.mode === 'provider'
                ? `Provider${message.reply.provider ? ' · ' + message.reply.provider : ''}${message.reply.model ? ' · ' + message.reply.model : ''}`
                : 'Local parser'}
            </span>
            {message.reply.changes.length > 0 && <ul>
              {message.reply.changes.map(change => <li key={change}>{change}</li>)}
            </ul>}
          </div>}
          {message.reply?.automation && message.reply.action !== 'clarify' && (
            <div className="chat-card">
              <div>
                <strong>{message.reply.automation.name}</strong>
                <span>
                  {message.reply.automation.trigger}
                  {message.reply.automation.run_time ? ' · ' + message.reply.automation.run_time + ' IST' : ''} ·{' '}
                  {message.reply.automation.enabled ? 'enabled' : 'disabled'} ·{' '}
                  {message.reply.automation.steps.length
                    ? message.reply.automation.steps.join(' → ')
                    : 'orchestrator plans'}
                </span>
                <small>{message.reply.automation.goal}</small>
              </div>
              <button type="button" onClick={onOpenAutomations}>
                <Icon name="zap" size={14} /> Open in Automations
              </button>
            </div>
          )}
        </div>
      </div>)}
      {busy && <div className="chat-row" data-role="assistant">
        <div className="chat-bubble chat-typing"><Skeleton label="Reading your request" shape="line" /></div>
      </div>}
    </div>

    <div className="chat-suggestions">
      {suggestions.map(text => <button key={text} type="button" disabled={busy}
        onClick={() => void send(text)}>{text}</button>)}
    </div>

    <form className="chat-form" onSubmit={submit}>
      <label className="chat-input-label" htmlFor="automation-chat-input">
        {context ? `Edit '${context.name}'` : 'Describe the work'}
      </label>
      <textarea id="automation-chat-input" rows={2} value={draft} disabled={busy}
        placeholder={context
          ? 'e.g. Rename to Morning Brief'
          : 'e.g. Create a study plan daily at 9 am'}
        onChange={event => setDraft(event.target.value)} onKeyDown={keydown} />
      <button type="submit" disabled={busy || !draft.trim()}>
        <Icon name="send" size={15} /> Send
      </button>
    </form>
    <p className="chat-note">
      Press Enter to send or Shift+Enter for a new line. Write in English or Hinglish.
      Each reply shows whether AI or the local parser handled your request. Never share API keys here.
    </p>
  </section>
}
