import { useState } from 'react'
import { BrandMark, Icon } from './Icon'
import './landing.css'

const examples = [
  {
    title: 'Study notes', goal: '“Help me revise databases for my exam”',
    steps: [
      ['search', 'Researcher', 'Explain it in simple words'],
      ['graduation-cap', 'Exam Coach', 'Make practice questions'],
    ],
    result: 'Easy revision notes and a quiz',
  },
  {
    title: 'Code review', goal: '“Check my new login code”',
    steps: [
      ['code', 'Code Builder', 'Suggest tests to try'],
      ['clipboard-check', 'Code Reviewer', 'Look for mistakes'],
    ],
    result: 'Review notes and tests',
  },
  {
    title: 'Research', goal: '“Compare these two ad campaigns”',
    steps: [
      ['search', 'Researcher', 'Compare what each one says'],
      ['bar-chart', 'AdLens Analyst', 'Review the ad itself'],
    ],
    result: 'A clear side-by-side comparison',
  },
]

const HOW_IT_WORKS = [
  {
    title: 'Say what you want done',
    text: 'Type it in your own words, like you would ask a person. No coding and no special commands.',
  },
  {
    title: 'AI helpers share the work',
    text: 'Hivora splits your task between AI helpers (called “agents”) — one might research while another writes.',
  },
  {
    title: 'Get one clear result',
    text: 'Their work comes back together as one easy-to-read report. Save it to run again whenever you like.',
  },
]

const WORDS = [
  ['Agent', 'an AI helper with one job, like researching or writing'],
  ['Workflow', 'helpers working together on your task, step by step'],
  ['Run', 'one time your task is done, from start to result'],
  ['Automation', 'a saved task that can run itself, e.g. every morning'],
]

function WorkflowExample() {
  const [example, setExample] = useState(examples[0])
  return <section className="workflow-demo" aria-label="Workflow examples">
    <div className="demo-header">
      <Icon name="workflow" size={20} />
      <span>See an example — helpers working together</span>
    </div>
    <div className="demo-canvas" aria-live="polite">
      <div className="demo-agent">
        <Icon name="workflow" size={22} />
        <div><strong>You ask</strong><span>{example.goal}</span></div>
      </div>
      <svg className="demo-wires" viewBox="0 0 100 40" preserveAspectRatio="none" aria-hidden="true">
        <path d="M50 0V9Q50 20 44 20H31Q25 20 25 31V40 M50 9Q50 20 56 20H69Q75 20 75 31V40" />
      </svg>
      <div className="demo-team">
        {example.steps.map(([icon, agent, task]) => <div key={agent} className="demo-agent">
          <Icon name={icon} size={21} />
          <div><strong>{agent}</strong><span>{task}</span></div>
        </div>)}
      </div>
      <svg className="demo-wires" viewBox="0 0 100 40" preserveAspectRatio="none" aria-hidden="true">
        <path d="M25 0V9Q25 20 31 20H44Q50 20 50 31V40 M75 0V9Q75 20 69 20H56Q50 20 50 31" />
      </svg>
      <div className="demo-output"><Icon name="file-text" size={19} />You get: {example.result}<Icon name="check-circle" size={18} /></div>
    </div>
    <div className="demo-picker" role="group" aria-label="Choose an example">
      {examples.map(item => <button type="button" key={item.title} aria-pressed={item === example}
        onClick={() => setExample(item)}>{item.title}</button>)}
    </div>
  </section>
}

export function Landing({ onAuth }: { onAuth: (mode: 'signin' | 'signup') => void }) {
  return <main className="landing">
    <header>
      <div className="auth-brand"><BrandMark /> Hivora</div>
      <nav aria-label="Account">
        <button type="button" onClick={() => onAuth('signin')}>Sign in</button>
        <button type="button" className="landing-primary" onClick={() => onAuth('signup')}>Create account</button>
      </nav>
    </header>
    <div className="landing-hero">
      <section>
        <p className="landing-eyebrow">No coding needed · Ready in about 2 minutes</p>
        <h1>Turn a goal into <span>an AI workflow.</span></h1>
        <p>
          Tell Hivora what you need — study notes, a post, a code check.
          A small team of AI helpers does the work together and gives you
          one clear result.
        </p>
        <p className="landing-byok">
          <strong>Free to use with your own free AI key.</strong>{' '}
          Hivora itself costs nothing. To run a task you add a free key from
          OpenRouter, Groq or Gemini during setup (about a minute, no card
          needed to start) — tasks then use your free allowance, not ours.
        </p>
        <button type="button" className="landing-primary" onClick={() => onAuth('signup')}>
          Get started <svg width="20" height="20" viewBox="0 0 20 20" fill="none" stroke="currentColor"
            strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M3 10h14m-6-6 6 6-6 6" />
          </svg>
        </button>
        <p className="landing-cta-note">Free account · No card · We guide you through setup, step by step</p>
      </section>
      <WorkflowExample />
    </div>

    <section className="landing-steps" aria-label="How Hivora works">
      <h2>How it works</h2>
      <ol>
        {HOW_IT_WORKS.map((step, i) => <li key={step.title}>
          <span className="landing-step-num" aria-hidden="true">{i + 1}</span>
          <h3>{step.title}</h3>
          <p>{step.text}</p>
        </li>)}
      </ol>
      <dl className="landing-words" aria-label="Words you will see, in plain English">
        {WORDS.map(([word, meaning]) => <div key={word}>
          <dt>{word}</dt><dd>= {meaning}</dd>
        </div>)}
      </dl>
    </section>

    <section className="landing-features" aria-label="Workspace features">
      <div>
        <Icon name="layers" size={26} />
        <h2>Pick your AI helpers</h2>
        <p>Choose helpers for research, study, writing or code — or just describe your task and let Hivora choose for you.</p>
      </div>
      <div>
        <Icon name="clock" size={26} />
        <h2>Tasks that run themselves</h2>
        <p>Save a task you repeat — like daily study notes — and have it run on its own every day or week. Read the results whenever you like.</p>
      </div>
      <div>
        <Icon name="activity" size={26} />
        <h2>Your key, your control</h2>
        <p>Tasks run on your own free key, kept private in your workspace. You can see how much you have used and remove the key any time.</p>
      </div>
    </section>
  </main>
}
