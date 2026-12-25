import './loading.css'

/** Match the incoming content while announcing just one accessible status. */
export function Skeleton({ label, rows = 3, shape = 'list' }: {
  label: string
  rows?: number
  shape?: 'line' | 'list' | 'canvas' | 'card'
}) {
  return <div className="skeleton" data-shape={shape} role="status" aria-label={label}>
    {Array.from({ length: shape === 'line' ? 1 : rows }, (_, i) =>
      <span aria-hidden="true" key={i}><i /><i /></span>)}
  </div>
}
