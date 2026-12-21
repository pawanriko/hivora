import type { Usage } from './types'

export function tokenCount(value?: number | null): string {
  return value == null ? 'not reported' : value.toLocaleString()
}

export function totalTokens(usage: Usage): string {
  const { prompt_tokens: prompt, completion_tokens: completion } = usage
  return tokenCount(prompt == null || completion == null ? null : prompt + completion)
}

export function tokenBreakdown(usage: Usage): string {
  return `Prompt ${tokenCount(usage.prompt_tokens)} · Completion ${tokenCount(usage.completion_tokens)}`
}
