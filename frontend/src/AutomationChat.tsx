import { Skeleton } from './Skeleton'
import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from 'react'
import { api } from './api'
import { Icon } from './Icon'
import type { Automation, AutomationChatReply, CrewTemplate } from './types'
import './chat.css'

// The chat endpoint also returns `kind`: "answer" for a question/small task
// answered in chat, "automation" for create/edit/clarify. Older replies
// without it are automation replies.
type ChatReply = AutomationChatReply & {
  kind?: 'answer' | 'automation'
  code?: string
}

interface Message {
  id: number
  role: 'user' | 'assistant'
  text: string
  reply?: ChatReply
  /** Automation card to show (template copy; chat replies carry their own). */
  automation?: Automation
  /** The question an answer replied to, for "make it an automation". */
  source?: string
  error?: boolean
}

interface Suggestion {
  label: string
  /** Text to send; defaults to the label. */
  send?: string
  /** Put this in the box instead of sending, so the user can finish it. */
  fill?: string
}

const askSuggestions: Suggestion[] = [
  { label: 'Explain database normalization in simple words' },
  { label: 'What is the difference between SQL and NoSQL?' },
]
const doNowSuggestions: Suggestion[] = [
  { label: 'Give me 5 ideas for a final-year project' },
  { label: 'Summarize this text…', fill: 'Summarize this: ' },
]
const automateSuggestions: Suggestion[] = [
  { label: 'Create weekly database study notes with Exam Coach' },
  { label: 'Summarize my research notes daily with Researcher' },
  { label: 'Create a daily automation to plan my study topics' },
]
const editSuggestions: Suggestion[] = [
  { label: 'What does this automation do?' },
  { label: 'Run it weekly at 9 am' },
  { label: 'Add Researcher' },
]

/**
 * Rough mirror of the server's intent check, only for the hint under the
 * box and the waiting label. The server decides for real.
 */
function looksLikeAnswer(text: string, editing: boolean): boolean {
  const low = text.trim().toLowerCase().replace(/\s+/g, ' ')
  if (!low) return false
  if (/^(please )?(summarize|summarise|rewrite|rephrase|translate)\b[^.!?]{0,30}\b(this|following|below)\b/.test(low)) return true
  if (/^(what|why|how)\b/.test(low) && /\b(automations?|hivora|templates?|agents?)\b/.test(low)) return true
  if (/\bautomations?\b/.test(low)) return false
  const scheduled = /\b(daily|weekly|hourly|every day|every week|every hour|roz|har din|har ghante|har hafte|per day)\b/.test(low)
  const editVerb = /\b(rename|disable|enable|band karo|chalu karo|hatao|add|remove)\b/.test(low)
  if (editing && (scheduled || editVerb)) {
    return /^(what|why|how|when|which)\b/.test(low) && !/\b(make|change|set|rename|disable|enable|add|remove)\b/.test(low)
  }
  if (scheduled) {
    return (/^(what|why|how|when|which|explain|give me|list|suggest|tell me)\b/.test(low)
      && !/\b(create|make|banao|set up|schedule)\b/.test(low))
  }
  if (low.replace(/[ .!]+$/, '').endsWith('?')) return true
  return /^(what|why|how|when|where|who|which|is|are|do|does|can|could|should|kya|kaise|kyun|explain|summarize|summarise|give me|list|brainstorm|suggest|write|draft|translate|rewrite|compare|define|describe|tell me|show me|samjhao|batao)\b/.test(low)
    || /\b(ideas? for|difference between|meaning of|in simple words|samjhao|batao)\b/.test(low)
}

let nextId = 1

const welcome = 'Describe a task and I can set it up as an automation that runs '
  + 'on a schedule — or just ask me a question, like “Explain SQL joins in '
  + 'simple words”, or give me a small job for right now, like “Give me 5 '
  + 'project ideas”. You can also start from a ready-made template below.'
const newChatText = 'What should your new automation do? Or ask me a question '
  + '— try “Explain recursion in simple words”.'

export function AutomationChat({ onOpenAutomations }: { onOpenAutomations: () => void }) {
  const [messages, setMessages] = useState<Message[]>([{
    id: nextId++, role: 'assistant', text: welcome,
  }])
  const [draft, setDraft] = useState('')
  const [busy, setBusy] = useState(false)
  const [busyLabel, setBusyLabel] = useState('Reading your request')
  const [contextId, setContextId] = useState<number | null>(null)
  const [loading, setLoading] = useState(true)
  const [known, setKnown] = useState<Automation[]>([])
  const [templates, setTemplates] = useState<CrewTemplate[]>([])
  const [copiedId, setCopiedId] = useState<number | null>(null)
  const scrollRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLTextAreaElement>(null)
  const idempotencyKeys = useRef(new Map<string, string>())
  const templateKeys = useRef(new Map<string, string>())

  useEffect(() => {
    let live = true
    // Both lists only feed the picker and template chips; chat works without.
    void Promise.allSettled([api.automations(), api.templates()]).then(([autos, crews]) => {
      if (!live) return
      if (autos.status === 'fulfilled') setKnown(autos.value)
      if (crews.status === 'fulfilled') setTemplates(crews.value)
      setLoading(false)
    })
    return () => { live = false }
  }, [])
  useEffect(() => {
    const node = scrollRef.current
    if (node) node.scrollTop = node.scrollHeight
  }, [messages, busy])

  const context = known.find(item => item.id === contextId) ?? null
  const draftIsAnswer = looksLikeAnswer(draft, context !== null)

  function remember(automation: Automation) {
    setContextId(automation.id)
    setKnown(current => [
      automation,
      ...current.filter(item => item.id !== automation.id),
    ])
  }

  async function send(text: string, forceNew = false) {
    const message = text.trim()
    if (!message || busy) return
    const targetId = forceNew ? null : contextId
    setBusy(true)
    setBusyLabel(looksLikeAnswer(message, targetId !== null)
      ? 'Thinking of an answer'
      : targetId !== null ? 'Updating your automation' : 'Setting up your automation')
    setDraft('')
    setMessages(current => [...current, { id: nextId++, role: 'user', text: message }])
    // Same message retried (e.g. after a timeout) reuses its key, so the
    // server returns the already-created automation instead of a duplicate.
    const keyFor = targetId + ':' + message
    if (!idempotencyKeys.current.has(keyFor)) {
      idempotencyKeys.current.set(keyFor,
        (crypto.randomUUID?.() ?? String(Date.now()) + '-' + Math.random()).replace(/[^A-Za-z0-9_-]/g, ''))
    }
    try {
      const reply = await api.automationChat(
        message, targetId, idempotencyKeys.current.get(keyFor),
      ) as ChatReply
      if (reply.automation && reply.kind !== 'answer') remember(reply.automation)
      setMessages(current => [...current, {
        id: nextId++, role: 'assistant', text: reply.reply, reply, source: message,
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

  async function useTemplate(template: CrewTemplate) {
    if (busy || template.unavailable.length) return
    setBusy(true)
    setBusyLabel('Copying the template')
    setMessages(current => [...current, {
      id: nextId++, role: 'user', text: 'Start from template: ' + template.name,
    }])
    try {
      // Reuse the key on retry so a lost response cannot copy it twice.
      if (!templateKeys.current.has(template.slug)) {
        templateKeys.current.set(template.slug, crypto.randomUUID())
      }
      const automation = await api.cloneTemplate(
        template.slug, templateKeys.current.get(template.slug)!,
      )
      remember(automation)
      setMessages(current => [...current, {
        id: nextId++,
        role: 'assistant',
        automation,
        text: `Copied “${template.name}” to your automations. It is in manual `
          + 'mode, so it will not run on its own yet. Edit its goal in '
          + 'Automations, press Run there when ready, or tell me a schedule '
          + 'here — for example “run daily at 9 am”.',
      }])
    } catch (err) {
      setMessages(current => [...current, {
        id: nextId++,
        role: 'assistant',
        error: true,
        text: err instanceof Error ? err.message : 'Could not copy that template.',
      }])
    } finally {
      setBusy(false)
    }
  }

  function pickSuggestion(suggestion: Suggestion) {
    if (suggestion.fill) {
      setDraft(suggestion.fill)
      inputRef.current?.focus()
      return
    }
    void send(suggestion.send ?? suggestion.label)
  }

  async function copyAnswer(message: Message) {
    try {
      await navigator.clipboard.writeText(message.text)
      setCopiedId(message.id)
    } catch { /* Clipboard can be unavailable; the text stays selectable. */ }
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
        ? `What would you like to change in “${picked.name}”? Try “run weekly” or “add Researcher” — or ask me a question about it.`
        : newChatText,
    }])
  }

  function kindLabel(reply: ChatReply): string {
    if (reply.kind === 'answer') return 'Answer'
    if (reply.action === 'created') return 'Automation created'
    if (reply.action === 'updated') return 'Automation updated'
    return 'Needs a bit more detail'
  }

  function suggestionGroup(title: string, items: Suggestion[]) {
    return <div className="chat-suggestion-group">
      <span>{title}</span>
      <div className="chat-suggestions">
        {items.map(item => <button key={item.label} type="button" disabled={busy}
          onClick={() => pickSuggestion(item)}>{item.label}</button>)}
      </div>
    </div>
  }

  return <section className="chat-view" aria-label="Automation chat">
    <div className="chat-toolbar">
      <label>
        <span>Chat about</span>
        {loading ? <Skeleton label="Loading chat automations" shape="line" /> : <select aria-label="Automation to edit" value={contextId ?? ''}
          onChange={event => pickContext(event.target.value)} disabled={busy}>
          <option value="">Ask anything / new automation</option>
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
          setDraft('')
          setMessages([{ id: nextId++, role: 'assistant', text: newChatText }])
        }}>
        New chat
      </button>
    </div>

    <div className="chat-scroll" ref={scrollRef} aria-live="polite">
      {messages.map(message => {
        const card = message.automation
          ?? (message.reply?.automation && message.reply.action !== 'clarify'
            ? message.reply.automation : null)
        const isAnswer = message.reply?.kind === 'answer'
        return <div key={message.id} className="chat-row" data-role={message.role}>
          <div className="chat-bubble" data-error={message.error || undefined}>
            <p>{message.text}</p>
            {message.reply && <div className="chat-meta">
              <span className="chat-kind" data-kind={isAnswer ? 'answer' : 'automation'}>
                {kindLabel(message.reply)}
              </span>
              <span className="chat-mode" data-mode={message.reply.mode}>
                {message.reply.mode === 'provider'
                  ? `Provider${message.reply.provider ? ' · ' + message.reply.provider : ''}${message.reply.model ? ' · ' + message.reply.model : ''}`
                  : message.reply.code === 'provider_key_required' && isAnswer
                    ? 'No provider key yet'
                    : 'Local parser'}
              </span>
              {message.reply.changes.length > 0 && <ul>
                {message.reply.changes.map(change => <li key={change}>{change}</li>)}
              </ul>}
            </div>}
            {isAnswer && message.reply?.mode === 'provider' && (
              <div className="chat-answer-actions">
                <button type="button" onClick={() => void copyAnswer(message)}>
                  <Icon name={copiedId === message.id ? 'check' : 'copy'} size={13} />
                  {copiedId === message.id ? 'Copied' : 'Copy answer'}
                </button>
                {message.source && <button type="button" disabled={busy}
                  onClick={() => void send(
                    'Create a daily automation to: ' + message.source, true,
                  )}>
                  <Icon name="zap" size={13} /> Make it a daily automation
                </button>}
              </div>
            )}
            {card && (
              <div className="chat-card">
                <div>
                  <strong>{card.name}</strong>
                  <span>
                    {card.trigger}
                    {card.run_time ? ' · ' + card.run_time + ' IST' : ''} ·{' '}
                    {card.enabled ? 'enabled' : 'disabled'} ·{' '}
                    {card.steps.length ? card.steps.join(' → ') : 'orchestrator plans'}
                  </span>
                  <small>{card.goal}</small>
                </div>
                <button type="button" onClick={onOpenAutomations}>
                  <Icon name="zap" size={14} /> Open in Automations
                </button>
              </div>
            )}
          </div>
        </div>
      })}
      {busy && <div className="chat-row" data-role="assistant">
        <div className="chat-bubble chat-typing">
          <span>{busyLabel}…</span>
          <Skeleton label={busyLabel} shape="line" />
        </div>
      </div>}
    </div>

    {context
      ? suggestionGroup(`Edit or ask about “${context.name}”`, editSuggestions)
      : <>
        {suggestionGroup('Ask a question', askSuggestions)}
        {suggestionGroup('Do a small task now', doNowSuggestions)}
        {suggestionGroup('Set up an automation', automateSuggestions)}
        {templates.length > 0 && <div className="chat-suggestion-group">
          <span>Start from a template</span>
          <div className="chat-suggestions">
            {templates.map(template => <button key={template.slug} type="button"
              disabled={busy || template.unavailable.length > 0}
              title={template.unavailable.length
                ? 'Needs these agents first: ' + template.unavailable.join(', ')
                : template.description}
              onClick={() => void useTemplate(template)}>
              {template.name}
            </button>)}
          </div>
        </div>}
      </>}

    <form className="chat-form" onSubmit={submit}>
      <label className="chat-input-label" htmlFor="automation-chat-input">
        {context
          ? `Edit or ask about '${context.name}'`
          : 'Ask a question, or describe an automation'}
      </label>
      <textarea id="automation-chat-input" rows={2} value={draft} disabled={busy}
        ref={inputRef}
        placeholder={context
          ? 'e.g. Run weekly at 9 am — or: What does this do?'
          : 'e.g. Explain SQL joins simply — or: Create daily study notes at 9 am'}
        onChange={event => setDraft(event.target.value)} onKeyDown={keydown} />
      <button type="submit" disabled={busy || !draft.trim()}>
        <Icon name="send" size={15} /> Send
      </button>
    </form>
    {draft.trim() && <p className="chat-hint">
      {draftIsAnswer
        ? context
          ? `Looks like a question about “${context.name}” — I'll answer here and change nothing.`
          : "Looks like a question — I'll answer here. Nothing will be scheduled."
        : context
          ? `Looks like an edit to “${context.name}”.`
          : "Looks like an automation — I'll set it up to run on a schedule."}
    </p>}
    <p className="chat-note">
      Press Enter to send or Shift+Enter for a new line. English or Hinglish
      both work. Questions are answered here; automations run on a schedule —
      every reply is labelled so you can tell which happened. Never share
      API keys here.
    </p>
  </section>
}
