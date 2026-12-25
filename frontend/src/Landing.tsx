import { useState } from 'react'
import { BrandMark, Icon } from './Icon'
import './landing.css'

const examples = [
  {
    title: 'Study notes', goal: 'Prepare for a database exam',
    steps: [
      ['search', 'Researcher', 'Explain joins'],
      ['graduation-cap', 'Exam Coach', 'Write practice questions'],
    ],
    result: 'Revision guide and quiz',
  },
  {
    title: 'Code review', goal: 'Check my new login code',
    steps: [
      ['code', 'Code Builder', 'Propose test cases'],
      ['clipboard-check', 'Code Reviewer', 'Find defects'],
    ],
    result: 'Review notes and tests',
  },
  {
    title: 'Research', goal: 'Compare two ad campaigns',
    steps: [
      ['search', 'Researcher', 'Compare claims'],
      ['bar-chart', 'AdLens Analyst', 'Review the creative'],
    ],
    result: 'Campaign comparison',
  },
]

function WorkflowExample() {
  const [example, setExample] = useState(examples[0])
  return <section className="workflow-demo" aria-label="Workflow examples">
    <div className="demo-header">
      <Icon name="workflow" size={20} />
      <span>Example workflow</span>
    </div>
    <div className="demo-canvas" aria-live="polite">
      <div className="demo-agent">
        <Icon name="workflow" size={22} />
        <div><strong>Orchestrator</strong><span>{example.goal}</span></div>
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
      <div className="demo-output"><Icon name="file-text" size={19} />{example.result}<Icon name="check-circle" size={18} /></div>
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
        <h1>Turn a goal into <span>an AI workflow.</span></h1>
        <p>Tell Hivora what you need. It assigns tasks to specialist agents and combines their work into one report.</p>
        <p className="landing-byok">
          <strong>Free to use with your own free AI provider key.</strong>{' '}
          Create a free OpenRouter, Groq or Gemini key and add it during setup —
          a key is required before your first run, and free tiers need no card to start.
        </p>
        <button type="button" className="landing-primary" onClick={() => onAuth('signup')}>
          Get started <svg width="20" height="20" viewBox="0 0 20 20" fill="none" stroke="currentColor"
            strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M3 10h14m-6-6 6 6-6 6" />
          </svg>
        </button>
      </section>
      <WorkflowExample />
    </div>
    <section className="landing-features" aria-label="Workspace features">
      <div>
        <Icon name="layers" size={26} />
        <h2>Choose your agents</h2>
        <p>Pick specialists for research, design, code, and study. Set their order or let Hivora plan the work.</p>
      </div>
      <div>
        <Icon name="clock" size={26} />
        <h2>Schedule repeat work</h2>
        <p>Save a workflow as an automation. Run it on demand, hourly, daily, or weekly and review past results.</p>
      </div>
      <div>
        <Icon name="activity" size={26} />
        <h2>Bring your own free key</h2>
        <p>Runs use your own free OpenRouter, Groq, or Gemini API key — add it in setup before your first run and follow token use in your private workspace.</p>
      </div>
    </section>
  </main>
}
