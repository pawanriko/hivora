import { useRef, useState } from 'react'
import { Icon } from './Icon'
import type { RunDetail, Task, Usage } from './types'
import { tokenBreakdown, totalTokens } from './usage'
import { ArtifactPreview } from './ArtifactPreview'
import './trace.css'

function cost(record: Usage) {
  const amount = record.estimated_cost_usd
  if (amount == null || !Number.isFinite(Number(amount))) return 'Not reported'
  if (Number(amount) > 0 && Number(amount) < .000001) return '< $0.000001'
  return new Intl.NumberFormat('en-US', {
    style: 'currency', currency: 'USD', maximumFractionDigits: 6,
  }).format(Number(amount))
}

function duration(task: Task) {
  if (!task.started_at) return 'Not started'
  if (!task.finished_at) return task.status === 'working' ? 'In progress' : 'Pending'
  const ms = Date.parse(task.finished_at) - Date.parse(task.started_at)
  if (!Number.isFinite(ms) || ms < 0) return 'Not reported'
  return ms < 1000 ? ms + ' ms' : (ms / 1000).toFixed(2) + ' s'
}

export function RunTrace({ run }: { run: RunDetail }) {
  const [open, setOpen] = useState(false)
  const dialog = useRef<HTMLDialogElement>(null)
  const tasks = [...run.tasks].sort((a, b) => a.wave - b.wave || a.sort_order - b.sort_order)
  return <div className="run-trace">
    <button type="button" aria-haspopup="dialog" onClick={() => { setOpen(true); dialog.current?.showModal() }}>
      <Icon name="activity" size={16} /> Run trace
    </button>
    <dialog ref={dialog} onClose={() => setOpen(false)} aria-labelledby="trace-heading">
      <header>
        <h2 id="trace-heading">Run #{run.id} · Trace and usage</h2>
        <button type="button" aria-label="Close trace" onClick={() => dialog.current?.close()}>
          <Icon name="x" size={18} />
        </button>
      </header>
      {open && <div className="trace-body">
        <dl>
          <div><dt>Total tokens</dt><dd>{totalTokens(run)}</dd></div>
          <div><dt>Estimated cost</dt><dd>{cost(run)}</dd></div>
          <div><dt>Model calls</dt><dd>{run.usage_calls ?? 'Not reported'}</dd></div>
        </dl>
        <p>{tokenBreakdown(run)}</p>
        <p>{Number(run.usd_per_million) > 0
          ? 'Estimated at $' + Number(run.usd_per_million) + ' per million tokens.'
          : 'Estimates assume free-tier usage.'} Check your provider for actual charges.</p>
        <h3>Goal</h3>
        <pre>{run.goal}</pre>
        <h3>Step timeline</h3>
        <p>Times show elapsed time between recorded start and finish. Tokens include retries. The orchestrator combines planning and synthesis.</p>
        {!tasks.length && <p>No steps recorded yet.</p>}
        <ol>
          {tasks.map(task => <li key={task.id}>
            <details>
              <summary>
                <strong>{task.wave} · {task.agent.name}</strong> <span data-state={task.status}>{task.status}</span>
                <small>{duration(task)} · Tokens {totalTokens(task)} · Est. {cost(task)}</small>
              </summary>
              <p>{tokenBreakdown(task)}</p>
              <h4>Input instruction</h4>
              <pre>{task.instruction}</pre>
              <h4>Output</h4>
              <pre>{task.output || 'No output recorded.'}</pre>
              <ArtifactPreview task={task} runId={run.id} compact />
            </details>
          </li>)}
        </ol>
        {run.final_result && <><h3>Final result</h3><pre>{run.final_result}</pre></>}
      </div>}
    </dialog>
  </div>
}
