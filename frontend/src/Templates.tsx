import { useMemo, useState } from 'react'
import { api, ApiError, isProviderKeyRequired, PROVIDER_KEY_REQUIRED_MESSAGE } from './api'
import { Icon } from './Icon'
import type { Automation, AutomationInput } from './types'
import './templates.css'

/**
 * Templates gallery (beginner-friendly, one-click automations).
 *
 * Wiring (coordinator): render <Templates /> in a new view, or pass callbacks:
 *   <Templates
 *     onCreated={(automation) => toast(automation)}
 *     onOpenAutomations={() => changeView('automations')}
 *     onOpenConnectors={() => changeView('connectors')}
 *   />
 * With no props, "Use template" creates the automation directly through
 * api.createAutomation(templateToAutomationInput(template)).
 * Pass onUse instead if you want to prefill a form: the component then hands
 * the template + a ready AutomationInput to you and does NOT call the API.
 */

export type TemplateCategory =
  | 'Daily life' | 'Work & web' | 'Content' | 'Study' | 'Developer' | 'Money'

export interface AutomationTemplate {
  /** Stable slug, safe to use as a React key / analytics id. */
  id: string
  name: string
  category: TemplateCategory
  /** Icon name understood by ./Icon (falls back to a circle if unknown). */
  icon: string
  /** One plain-language sentence: what this is for. */
  description: string
  /** "What you get" bullets, in beginner words. */
  whatItDoes: string[]
  /** Human schedule suggestion, e.g. "Every day · 8:00 AM IST". */
  scheduleLabel: string
  /** What to personalize after adding ('' when it works as-is). */
  customize: string
  /**
   * True when the saved goal contains a placeholder the user must fill in.
   * Such templates are saved paused (enabled: false) so they never run
   * with placeholder text; the card says so plainly.
   */
  needsSetup: boolean
  /** Ready-to-save automation payload (steps: [] = Orchestrator plans). */
  input: AutomationInput
}

export interface TemplatesProps {
  /**
   * Optional delegate (e.g. prefill the Automations form). When provided,
   * the component does not call the API itself. May return a promise;
   * the button shows a busy state until it settles.
   */
  onUse?: (template: AutomationTemplate, input: AutomationInput) => void | Promise<void>
  /** Called after the default API create succeeds. */
  onCreated?: (automation: Automation, template: AutomationTemplate) => void
  /** Optional "View in Automations" action shown after a successful add. */
  onOpenAutomations?: () => void
  /** Optional action shown when a provider key is required. */
  onOpenConnectors?: () => void
}

/** Deep-enough copy so callers can edit the payload without mutating TEMPLATES. */
export function templateToAutomationInput(template: AutomationTemplate): AutomationInput {
  return {
    ...template.input,
    steps: [...template.input.steps],
    approval_steps: [...(template.input.approval_steps ?? [])],
  }
}

const base = {
  steps: [] as string[],
  approval_steps: [] as string[],
  model: '',
} satisfies Partial<AutomationInput>

export const TEMPLATES: AutomationTemplate[] = [
  {
    id: 'daily-morning-brief',
    name: 'Daily morning brief',
    category: 'Daily life',
    icon: 'sun',
    description: 'Start your day with one short, clear summary instead of opening ten apps.',
    whatItDoes: [
      'Picks the most important things to know today',
      'Gives you a simple top-3 focus list for the day',
      'Ends with one small, doable first step',
    ],
    scheduleLabel: 'Every day · 8:00 AM IST',
    customize: 'Add your city, work, or topics to the goal to make it personal.',
    needsSetup: false,
    input: {
      ...base,
      name: 'Daily morning brief',
      goal:
        'Prepare my morning brief for today. Keep it short and easy to read: ' +
        '(1) the most important news and updates I should know, with sources, ' +
        '(2) a top-3 focus list for a productive day, and (3) one small first step I can do in 10 minutes. ' +
        'Use plain language, skip hype, and clearly say if you could not check something live.',
      trigger: 'daily',
      enabled: true,
      run_time: '08:00',
    },
  },
  {
    id: 'website-watch-analyze',
    name: 'Website watch & analyze',
    category: 'Work & web',
    icon: 'search',
    description: 'Keep an eye on a website you care about and get a simple report on what matters.',
    whatItDoes: [
      'Reviews the public pages of the website you choose',
      'Explains what the site does well and what looks weak',
      'Suggests clear, practical improvements',
    ],
    scheduleLabel: 'Every day · 10:00 AM IST',
    customize: 'Replace the website placeholder in the goal with your site, then switch it on.',
    needsSetup: true,
    input: {
      ...base,
      name: 'Website watch & analyze',
      goal:
        'Analyze this website: [paste your website address here]. ' +
        'Look at its public pages only. Summarize what the site offers, who it is for, ' +
        'what looks strong, what looks confusing or outdated, and give 5 practical improvements ' +
        'in priority order. Cite the pages you used, and say clearly if a page could not be reached. ' +
        'Do not log in, submit forms, or change anything on the site.',
      trigger: 'daily',
      enabled: false,
      run_time: '10:00',
    },
  },
  {
    id: 'content-ideas-daily',
    name: 'Content ideas daily',
    category: 'Content',
    icon: 'file-text',
    description: 'Never stare at a blank page — get fresh, ready-to-use content ideas every morning.',
    whatItDoes: [
      'Suggests 5 ideas with a hook for each one',
      'Explains who each idea is for and why it can work',
      'Picks the single best idea to start with today',
    ],
    scheduleLabel: 'Every day · 9:30 AM IST',
    customize: 'Add your topic or niche (for example: fitness, coding, cooking) to the goal.',
    needsSetup: false,
    input: {
      ...base,
      name: 'Content ideas daily',
      goal:
        'Give me 5 fresh content ideas for today for a creator who posts about technology and productivity ' +
        '(I can edit this topic). For each idea give: a scroll-stopping hook, the main points to cover, ' +
        'who it is for, and the best format (reel, post, or video). Avoid repeating generic advice, ' +
        'keep the language simple, and finish by recommending the one idea I should make first today. ' +
        'Draft ideas only — do not publish anything.',
      trigger: 'daily',
      enabled: true,
      run_time: '09:30',
    },
  },
  {
    id: 'study-helper',
    name: 'Study helper',
    category: 'Study',
    icon: 'graduation-cap',
    description: 'Revise a little every day with simple explanations and practice questions.',
    whatItDoes: [
      'Explains one topic in simple words with an example',
      'Gives you practice questions to test yourself',
      'Ends with a 5-minute recap you can re-read',
    ],
    scheduleLabel: 'Every day · 7:00 PM IST',
    customize: 'Replace the subject placeholder in the goal with what you are studying, then switch it on.',
    needsSetup: true,
    input: {
      ...base,
      name: 'Study helper',
      goal:
        'Help me study this subject: [write your subject and current chapter here]. ' +
        'Pick one important topic and teach it step by step in simple language: definition first, ' +
        'then a real-life example, then the key points to remember for an exam. ' +
        'Add 5 practice questions (with answers at the end) and a short 5-minute recap. ' +
        'If I have not named a chapter yet, start with the most fundamental topic and say so.',
      trigger: 'daily',
      enabled: false,
      run_time: '19:00',
    },
  },
  {
    id: 'github-digest',
    name: 'GitHub digest',
    category: 'Developer',
    icon: 'git-branch',
    description: 'A short daily summary of what changed in the projects you follow.',
    whatItDoes: [
      'Summarizes recent activity in plain language',
      'Highlights anything that needs your attention',
      'Suggests the next small task to pick up',
    ],
    scheduleLabel: 'Every day · 9:00 AM IST',
    customize: 'Replace the repository placeholder in the goal with your repo, then switch it on.',
    needsSetup: true,
    input: {
      ...base,
      name: 'GitHub digest',
      goal:
        'Prepare a short digest for this GitHub repository: [paste the repository address here]. ' +
        'Summarize recent public activity (commits, issues, and pull requests you can actually see), ' +
        'flag anything that looks blocked or urgent, and suggest one small next task. ' +
        'Only report what you could verify from public information or links I provide — ' +
        'never invent commits, issues, or numbers, and say clearly if you could not access the repository.',
      trigger: 'daily',
      enabled: false,
      run_time: '09:00',
    },
  },
  {
    id: 'news-summary',
    name: 'News summary',
    category: 'Daily life',
    icon: 'layers',
    description: 'The day’s important news in a few minutes, without the noise.',
    whatItDoes: [
      'Covers the top stories that actually matter',
      'Explains why each story matters to you',
      'Separates confirmed facts from early reports',
    ],
    scheduleLabel: 'Every day · 8:30 AM IST',
    customize: 'Add your city, country, or favourite topics to the goal.',
    needsSetup: false,
    input: {
      ...base,
      name: 'News summary',
      goal:
        'Summarize today’s most important news for a reader in India who follows technology, business, and local news ' +
        '(I can edit these topics). Give the top 5 stories: what happened, why it matters, and a source for each. ' +
        'Keep it neutral and factual, clearly separate confirmed facts from early or unconfirmed reports, ' +
        'and say if you could not check the latest news live.',
      trigger: 'daily',
      enabled: true,
      run_time: '08:30',
    },
  },
  {
    id: 'price-deal-watch',
    name: 'Price / deal watch',
    category: 'Money',
    icon: 'circle-dollar-sign',
    description: 'Track a product you want and get told when the price looks worth it.',
    whatItDoes: [
      'Checks current prices for the product you choose',
      'Compares the options and explains the differences',
      'Gives a clear buy / wait recommendation',
    ],
    scheduleLabel: 'Every day · 11:00 AM IST',
    customize: 'Replace the product and budget placeholders in the goal, then switch it on.',
    needsSetup: true,
    input: {
      ...base,
      name: 'Price / deal watch',
      goal:
        'Watch prices for this product: [write the product name here]. My budget is [write your budget, e.g. ₹20,000]. ' +
        'Check current prices from sources you can actually reach, compare the main options (price, seller, key differences), ' +
        'and tell me clearly whether to buy now or wait, and why. Prices change quickly, so show the date and source for every price ' +
        'and remind me to verify before paying. Never place an order or make a payment for me.',
      trigger: 'daily',
      enabled: false,
      run_time: '11:00',
    },
  },
  {
    id: 'social-post-ideas',
    name: 'Social post ideas',
    category: 'Content',
    icon: 'message-circle',
    description: 'A week of ready-to-edit social posts, planned in one go.',
    whatItDoes: [
      'Plans 7 post ideas, one for each day',
      'Writes a draft caption and hook for each post',
      'Mixes teaching, story, and engagement posts',
    ],
    scheduleLabel: 'Every week · 10:00 AM IST',
    customize: 'Add your platform and topic (for example: Instagram, fitness tips) to the goal.',
    needsSetup: false,
    input: {
      ...base,
      name: 'Social post ideas',
      goal:
        'Plan 7 social media posts for my week. I post about technology and productivity ' +
        '(I can edit this topic and platform). For each day give: the post idea, a strong opening hook, ' +
        'a ready-to-edit caption in simple language, and a call to action. Mix teaching posts, a personal-story post, ' +
        'and an engagement question. Drafts only — do not publish or schedule anything for me.',
      trigger: 'weekly',
      enabled: true,
      run_time: '10:00',
    },
  },
]

export const TEMPLATE_CATEGORIES: Array<'All' | TemplateCategory> = [
  'All',
  ...Array.from(new Set(TEMPLATES.map(template => template.category))),
]

interface TemplateError {
  id: string
  message: string
  code: string | null
}

export function Templates({ onUse, onCreated, onOpenAutomations, onOpenConnectors }: TemplatesProps) {
  const [category, setCategory] = useState<'All' | TemplateCategory>('All')
  const [query, setQuery] = useState('')
  const [pendingId, setPendingId] = useState('')
  const [created, setCreated] = useState<Record<string, Automation>>({})
  const [handedOff, setHandedOff] = useState<Record<string, boolean>>({})
  const [error, setError] = useState<TemplateError | null>(null)
  const [notice, setNotice] = useState('')

  const visible = useMemo(() => {
    const needle = query.trim().toLowerCase()
    return TEMPLATES.filter(template => {
      if (category !== 'All' && template.category !== category) return false
      if (!needle) return true
      const haystack = [
        template.name, template.category, template.description,
        template.scheduleLabel, ...template.whatItDoes,
      ].join(' ').toLowerCase()
      return haystack.includes(needle)
    })
  }, [category, query])

  async function useTemplate(template: AutomationTemplate) {
    if (pendingId || created[template.id]) return
    setPendingId(template.id)
    setError(null)
    setNotice('')
    try {
      const input = templateToAutomationInput(template)
      if (onUse) {
        await onUse(template, input)
        setHandedOff(current => ({ ...current, [template.id]: true }))
        setNotice(`“${template.name}” is ready — finish reviewing it in Automations.`)
      } else {
        const automation = await api.createAutomation(input)
        setCreated(current => ({ ...current, [template.id]: automation }))
        setNotice(template.needsSetup
          ? `“${automation.name}” added and paused. Personalize its goal in Automations, then switch it on.`
          : `“${automation.name}” added. It will run on its schedule, or press Run now in Automations.`)
        onCreated?.(automation, template)
      }
    } catch (err) {
      setError({
        id: template.id,
        message: err instanceof Error ? err.message : 'Could not add this template. Try again.',
        code: err instanceof ApiError ? err.code ?? null : null,
      })
    } finally {
      setPendingId('')
    }
  }

  return <section className="tpl-view" aria-label="Templates">
    <header className="tpl-head">
      <div>
        <h2>Start with a template</h2>
        <p>
          Pick one and it is added to your Automations in one click — no setup
          knowledge needed. You can edit the wording, schedule, or switch it
          off at any time. Templates marked “Needs your details” start paused
          until you personalize them.
        </p>
      </div>
      <label className="tpl-search">
        <span className="tpl-sr-only">Search templates</span>
        <Icon name="search" size={16} />
        <input
          type="search"
          value={query}
          placeholder="Search templates…"
          onChange={event => setQuery(event.target.value)}
        />
      </label>
    </header>

    <div className="tpl-filters" role="group" aria-label="Filter templates by category">
      {TEMPLATE_CATEGORIES.map(name => {
        const count = name === 'All'
          ? TEMPLATES.length
          : TEMPLATES.filter(template => template.category === name).length
        return <button
          key={name}
          type="button"
          className="tpl-chip"
          aria-pressed={category === name}
          onClick={() => setCategory(name)}
        >
          {name} <span>{count}</span>
        </button>
      })}
    </div>

    {notice && <div className="tpl-notice" role="status">
      <Icon name="check-circle" size={16} />
      <span>{notice}</span>
      {onOpenAutomations && <button type="button" onClick={onOpenAutomations}>
        View in Automations
      </button>}
    </div>}

    {visible.length === 0
      ? <div className="tpl-empty">
          <p>No templates match that search.</p>
          <button type="button" onClick={() => { setQuery(''); setCategory('All') }}>
            Show all templates
          </button>
        </div>
      : <div className="tpl-grid">
          {visible.map(template => {
            const isCreated = Boolean(created[template.id])
            const isPending = pendingId === template.id
            const cardError = error?.id === template.id ? error : null
            const needsKey = cardError !== null &&
              (cardError.code === 'provider_key_required' || isProviderKeyRequired(cardError.message))
            return <article className="tpl-card" key={template.id}>
              <div className="tpl-card-top">
                <span className="tpl-icon"><Icon name={template.icon} size={20} /></span>
                <span className="tpl-category">{template.category}</span>
                {template.needsSetup && <span className="tpl-badge">Needs your details</span>}
              </div>
              <h3>{template.name}</h3>
              <p className="tpl-description">{template.description}</p>
              <div>
                <h4>What you get</h4>
                <ul className="tpl-gets">
                  {template.whatItDoes.map(line => <li key={line}>
                    <Icon name="check" size={14} /> <span>{line}</span>
                  </li>)}
                </ul>
              </div>
              <p className="tpl-schedule">
                <Icon name="clock" size={14} />
                <span>
                  Suggested schedule: <strong>{template.scheduleLabel}</strong>
                  {template.needsSetup
                    ? ' · starts paused until you personalize it'
                    : ' · starts switched on'}
                </span>
              </p>
              <p className="tpl-customize">{template.customize}</p>
              <details className="tpl-goal">
                <summary>See the exact goal it will save</summary>
                <p>{template.input.goal}</p>
              </details>
              {cardError && <p className="tpl-error" role="alert">
                {needsKey
                  ? <>
                      {/provider_key_required|missing_key/.test(cardError.message)
                        ? PROVIDER_KEY_REQUIRED_MESSAGE
                        : cardError.message}
                      {onOpenConnectors && <> {' '}
                        <button type="button" onClick={onOpenConnectors}>
                          Add a free key in Connectors
                        </button>
                      </>}
                    </>
                  : cardError.message}
              </p>}
              {handedOff[template.id] && !isCreated &&
                <p className="tpl-handed" role="status">Template selected — finish in Automations.</p>}
              <button
                type="button"
                className="tpl-use"
                aria-label={isCreated ? template.name + ' added' : 'Use template: ' + template.name}
                disabled={Boolean(pendingId) || isCreated}
                onClick={() => void useTemplate(template)}
              >
                <Icon name={isCreated ? 'check' : 'zap'} size={15} />
                {isCreated
                  ? 'Added to your automations'
                  : isPending
                    ? onUse ? 'Opening…' : 'Adding…'
                    : cardError ? 'Try again' : 'Use template'}
              </button>
            </article>
          })}
        </div>}

    <p className="tpl-footnote">
      Scheduled automations run when Hivora is awake; on free hosting that can
      be after the exact time. Nothing is posted, bought, or sent for you —
      templates only prepare results for you to review.
    </p>
  </section>
}

export default Templates
