import { useRef, useState } from 'react'
import { Icon } from './Icon'
import type { Task } from './types'
import './artifact.css'

/**
 * Preview for a generated single-file HTML artifact (Kai Builder).
 *
 * The HTML is untrusted model output, so it is only ever rendered in an
 * iframe with `sandbox="allow-scripts"` and `srcDoc`:
 * - allow-scripts (not sandbox="") because a generated website/app needs
 *   its own JS to work — menus, animations, small interactions. With
 *   sandbox="" the preview would look broken for most builds.
 * - No allow-same-origin: the frame gets an opaque origin, so its scripts
 *   cannot read Hivora's cookies, localStorage or DOM, and cannot make
 *   credentialed requests as the signed-in user.
 * - No allow-top-navigation / allow-popups / allow-forms / allow-modals /
 *   allow-downloads: it cannot navigate Hivora away, open windows, submit
 *   forms, or trigger downloads from inside the preview.
 * "Open larger preview" reuses the same sandboxed frame in a dialog. It
 * deliberately does NOT open a blob: URL in a new tab — a blob URL inherits
 * Hivora's origin, so the generated scripts would run as Hivora there.
 * Downloading the .html file is the way to keep/open it outside Hivora.
 */
export function ArtifactPreview({ task, runId, compact = false }: {
  task: Task
  runId?: number
  compact?: boolean
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [dialogOpen, setDialogOpen] = useState(false)
  const artifact = task.artifact
  if (!artifact || artifact.kind !== 'html' || !artifact.html) return null
  const html = artifact.html
  const title = task.title || 'Generated website'
  const fileName = `hivora-${runId ? `run-${runId}-` : ''}task-${task.id}.html`

  function download() {
    const url = URL.createObjectURL(new Blob([html], { type: 'text/html;charset=utf-8' }))
    const link = document.createElement('a')
    link.href = url
    link.download = fileName
    link.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  }

  const frame = (large: boolean) => (
    <iframe
      className={large ? 'artifact-frame artifact-frame-large' : 'artifact-frame'}
      title={`Preview: ${title}`}
      sandbox="allow-scripts"
      srcDoc={html}
      referrerPolicy="no-referrer"
      loading="lazy"
    />
  )

  return (
    <section className="artifact-preview" data-compact={compact || undefined}
      aria-label={`Generated website preview: ${title}`}>
      <div className="artifact-heading">
        <div>
          <strong><Icon name="panels-top-left" size={15} /> {title}</strong>
          <span>
            Built by {task.agent.name} · single-file HTML · {(html.length / 1024).toFixed(1)} KB
            {' '}· sandboxed preview
          </span>
        </div>
        <div className="artifact-actions">
          <button type="button" aria-haspopup="dialog"
            onClick={() => { setDialogOpen(true); dialog.current?.showModal() }}>
            <Icon name="maximize-2" size={14} /> Open preview
          </button>
          <button type="button" onClick={download}>
            <Icon name="download" size={14} /> Download HTML
          </button>
        </div>
      </div>
      {frame(false)}
      <dialog ref={dialog} className="artifact-dialog" aria-label={`Preview: ${title}`}
        onClose={() => setDialogOpen(false)}>
        <header>
          <strong>{title}</strong>
          <div className="artifact-actions">
            <button type="button" onClick={download}>
              <Icon name="download" size={14} /> Download HTML
            </button>
            <button type="button" aria-label="Close preview"
              onClick={() => dialog.current?.close()}>
              <Icon name="x" size={16} />
            </button>
          </div>
        </header>
        {dialogOpen && frame(true)}
      </dialog>
    </section>
  )
}

/** HTML-artifact tasks of a run, Kai Builder first. */
export function artifactTasks(tasks: Task[]): Task[] {
  return tasks
    .filter(task => task.artifact?.kind === 'html' && !!task.artifact.html)
    .sort((a, b) =>
      Number(b.agent.slug === 'kai-builder') - Number(a.agent.slug === 'kai-builder')
      || a.wave - b.wave || a.sort_order - b.sort_order)
}
