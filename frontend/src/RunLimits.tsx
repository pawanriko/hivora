import type { RunLimits } from './types'
import './run-controls.css'

export interface LimitDraft { tokens: string; cost: string; rate: string }
export const emptyLimits: LimitDraft = { tokens: '', cost: '', rate: '' }

export function limitsFrom(row: RunLimits): LimitDraft {
  return {
    tokens: row.token_limit == null ? '' : String(row.token_limit),
    cost: row.cost_limit_usd ?? '',
    rate: row.usd_per_million && Number(row.usd_per_million) > 0 ? row.usd_per_million : '',
  }
}

export function parseLimits({ tokens, cost, rate }: LimitDraft, editing = false): RunLimits {
  if (tokens && (!/^\d+$/.test(tokens) || Number(tokens) < 1 || Number(tokens) > 2147483647)) {
    throw new Error('Enter a token limit from 1 to 2,147,483,647.')
  }
  const dollars = /^(?:\d{1,6}(?:\.\d{1,6})?|\.\d{1,6})$/
  if (cost && (!dollars.test(cost) || Number(cost) <= 0)) {
    throw new Error('Use a positive cost limit with up to six digits on either side of the decimal point.')
  }
  if ((rate && !dollars.test(rate)) || (cost && !(Number(rate) > 0))) {
    throw new Error('Enter the estimated price per million tokens. A cost limit needs a positive price.')
  }
  return {
    ...(tokens || editing ? { token_limit: tokens ? Number(tokens) : null } : {}),
    ...(cost || editing ? { cost_limit_usd: cost || null } : {}),
    ...(rate || editing ? { usd_per_million: rate || '0' } : {}),
  }
}

export function LimitFields({ value, onChange, disabled }: {
  value: LimitDraft
  onChange: (limits: LimitDraft) => void
  disabled: boolean
}) {
  return <details className="limit-fields">
    <summary>Run limits &amp; cost</summary>
    <div>
      <p>Optional limits apply to each run. Hivora checks usage after each model call, so a final call can exceed a limit.</p>
      <label>Token limit
        <input type="text" inputMode="numeric" value={value.tokens} disabled={disabled} placeholder="No limit"
          onChange={event => onChange({ ...value, tokens: event.target.value.trim() })} />
      </label>
      <label>Cost limit (USD)
        <input type="text" inputMode="decimal" value={value.cost} disabled={disabled} placeholder="No limit"
          onChange={event => onChange({ ...value, cost: event.target.value.trim() })} />
      </label>
      <label>USD per million tokens
        <input type="text" inputMode="decimal" value={value.rate} disabled={disabled} placeholder="Your estimated rate"
          onChange={event => onChange({ ...value, rate: event.target.value.trim() })} />
      </label>
      <p>The estimate uses one rate for input and output tokens. Your provider’s bill may differ.</p>
    </div>
  </details>
}
