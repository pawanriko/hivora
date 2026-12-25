import { useState } from 'react'
import type { RunDetail, Task } from './types'

function StepReview({ task, busy, onApprove, onReject }: {
  task: Task
  busy: boolean
  onApprove: (instruction?: string) => void
  onReject: () => void
}) {
  const [instruction, setInstruction] = useState(task.instruction)
  const changed = instruction !== task.instruction
  return <section className="step-review" aria-label="Step approval">
    <h3>Waiting for approval · {task.agent.name}</h3>
    <p>The run is paused. Review or edit this instruction before continuing. Rejecting it ends the run.</p>
    <label>Step instruction
      <textarea rows={3} value={instruction} disabled={busy} maxLength={2000}
        onChange={event => setInstruction(event.target.value)} />
    </label>
    <div>
      <button type="button" disabled={busy || (changed && !instruction.trim())}
        onClick={() => onApprove(changed ? instruction.trim() : undefined)}>
        {changed ? 'Save edits and approve' : 'Approve and resume'}
      </button>
      <button type="button" className="reject-step" disabled={busy} onClick={onReject}>Reject step</button>
    </div>
  </section>
}

export type StepActionsProps = {
  busy: boolean
  onDecide: (id: number, action: 'approve' | 'reject', instruction?: string) => Promise<void>
  onRetry: (taskId: number) => Promise<void>
}

export function StepActions({ run, busy, onDecide, onRetry }: StepActionsProps & { run: RunDetail }) {
  if (run.status === 'paused') {
    const approval = run.approvals.find(item => item.task_id != null && item.status === 'pending')
    const task = run.tasks.find(item => item.id === approval?.task_id)
    if (!approval || !task) return <p role="alert">Reopen this run from Executions to refresh the paused step.</p>
    return <StepReview key={approval.id} task={task} busy={busy}
      onApprove={instruction => void onDecide(approval.id, 'approve', instruction)}
      onReject={() => void onDecide(approval.id, 'reject')} />
  }
  if (run.status !== 'failed') return null
  return <>{run.tasks.filter(task => task.retryable === true).map(task =>
    <section key={task.id} className="step-review" aria-label="Resume from checkpoint">
      <h3>Retry {task.agent.name}</h3>
      <p>This resumes the same run. Completed steps and token usage are kept.</p>
      <div><button type="button" disabled={busy} onClick={() => void onRetry(task.id)}>Retry step</button></div>
    </section>)}</>
}
