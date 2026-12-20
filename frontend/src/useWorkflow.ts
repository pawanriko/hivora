import { useCallback, useEffect, useRef, useState } from 'react'
import { api, ApiError, type Decision } from './api'
import type { Agent, RunDetail, RunSummary } from './types'

function message(error: unknown): string {
  return error instanceof Error ? error.message : 'Something went wrong with the request.'
}

type ActiveRequest = { controller: AbortController; kind: 'open' | 'write' }

export function useWorkflow() {
  const [agents, setAgents] = useState<Agent[]>([])
  const [run, setRun] = useState<RunDetail | null>(null)
  const [runs, setRuns] = useState<RunSummary[]>([])
  const [goal, setGoal] = useState('Build a Django REST API for a habit tracker and review the code.')
  const [busy, setBusy] = useState(false)
  const [loading, setLoading] = useState(true)
  const [catalogue, setCatalogue] = useState<'loading' | 'ready' | 'error'>('loading')
  const [hasMore, setHasMore] = useState(false)
  const [historyOffset, setHistoryOffset] = useState(0)
  const [error, setError] = useState<string | null>(null)
  const [historyLoading, setHistoryLoading] = useState(true)
  const [historyError, setHistoryError] = useState<string | null>(null)
  const roster = useRef<AbortController | null>(null)
  const history = useRef<AbortController | null>(null)
  const current = useRef<ActiveRequest | null>(null)

  const refreshHistory = useCallback(async () => {
    history.current?.abort()
    const controller = new AbortController()
    history.current = controller
    setHistoryLoading(true)
    setHistoryError(null)
    try {
      const items = await api.runs(controller.signal)
      if (!controller.signal.aborted) {
        setRuns(items)
        setHistoryOffset(items.length)
        setHasMore(items.length === 50)
      }
    } catch (err) {
      if (!controller.signal.aborted) setHistoryError(message(err))
    } finally {
      if (!controller.signal.aborted) setHistoryLoading(false)
    }
  }, [])

  async function loadMoreHistory() {
    if (historyLoading || !hasMore) return
    history.current?.abort()
    const controller = new AbortController()
    history.current = controller
    setHistoryLoading(true)
    setHistoryError(null)
    try {
      const items = await api.runs(controller.signal, historyOffset)
      if (!controller.signal.aborted) {
        setRuns(previous => {
          const known = new Set(previous.map(item => item.id))
          return [...previous, ...items.filter(item => !known.has(item.id))]
        })
        setHistoryOffset(previous => previous + items.length)
        setHasMore(items.length === 50)
      }
    } catch (err) {
      if (!controller.signal.aborted) setHistoryError(message(err))
    } finally {
      if (!controller.signal.aborted) setHistoryLoading(false)
    }
  }

  const reloadAgents = useCallback(async () => {
    roster.current?.abort()
    const controller = new AbortController()
    roster.current = controller
    const { signal } = controller
    setLoading(true)
    setCatalogue('loading')
    setError(null)
    try {
      const items = await api.agents(signal)
      if (!signal.aborted) { setAgents(items); setCatalogue('ready') }
    } catch (err) {
      if (!signal.aborted) { setCatalogue('error'); setError(message(err)) }
    } finally {
      if (!signal.aborted) setLoading(false)
    }
  }, [])

  useEffect(() => {
    void reloadAgents()
    void refreshHistory()
    return () => {
      roster.current?.abort()
      history.current?.abort()
      current.current?.controller.abort()
    }
  }, [refreshHistory, reloadAgents])

  const activeId = run && (run.status === 'queued' || run.status === 'running') ? run.id : null

  useEffect(() => {
    // Phase 1 normally returns a completed run. Only poll real in-flight work.
    if (activeId === null || busy) return
    const controller = new AbortController()
    const { signal } = controller
    let timer: ReturnType<typeof setTimeout>
    const poll = async () => {
      try {
        const updated = await api.run(activeId, signal)
        if (signal.aborted || current.current) return
        setRun(updated)
        if (updated.status === 'done' || updated.status === 'failed') {
          void refreshHistory()
          return
        }
        timer = setTimeout(poll, 1500)
      } catch (err) {
        if (!signal.aborted && !current.current) {
          setError(message(err) + ' Reopen the run from Executions to resume updates.')
        }
      }
    }
    timer = setTimeout(poll, 1500)
    return () => {
      clearTimeout(timer)
      controller.abort()
    }
  }, [activeId, busy, refreshHistory])

  // New selections supersede slow detail reads. Never overlap or retry writes.
  async function perform(kind: ActiveRequest['kind'], work: (signal: AbortSignal) => Promise<void>) {
    if (current.current?.kind === 'write') return false
    current.current?.controller.abort()
    const controller = new AbortController()
    current.current = { kind, controller }
    setBusy(true)
    setError(null)
    try {
      await work(controller.signal)
      return !controller.signal.aborted
    } catch (err) {
      if (!controller.signal.aborted) setError(message(err))
      return false
    } finally {
      if (!controller.signal.aborted) {
        current.current = null
        setBusy(false)
      }
    }
  }

  async function execute(): Promise<RunDetail | null> {
    const text = goal.trim()
    if (!text || Array.from(text).length > 4000) {
      setError('Enter a goal between 1 and 4,000 characters.')
      return null
    }
    let result: RunDetail | null = null
    const ok = await perform('write', async signal => {
      const created = await api.createRun(text, signal)
      if (signal.aborted) return
      result = created
      setRun(created)
      void refreshHistory()
    })
    return ok ? result : null
  }

  async function openRun(id: number): Promise<boolean> {
    return perform('open', async signal => {
      const selected = await api.run(id, signal)
      if (signal.aborted) return
      setRun(selected)
      setGoal(selected.goal)
    })
  }

  async function decide(id: number, action: Decision): Promise<void> {
    if (!run || !run.approvals.some(item => item.id === id && item.status === 'pending')) return
    await perform('write', async signal => {
      try {
        const updated = await api.decide(id, action, signal)
        if (signal.aborted) return
        if (updated.run !== run.id) throw new ApiError(200, 'Unexpected approval response. Reopen the execution to verify its decision.')
        setRun(previous => previous?.id === run.id
          ? { ...previous, approvals: previous.approvals.map(item => item.id === id ? updated : item) }
          : previous)
      } catch (err) {
        // Another browser may already have recorded the opposite decision.
        if (err instanceof ApiError && err.status === 409 && !signal.aborted) {
          const fresh = await api.run(run.id, signal)
          if (!signal.aborted) setRun(fresh)
        }
        throw err
      }
    })
  }

  return {
    agents, run, runs, goal, setGoal, busy, loading, catalogue, hasMore, loadMoreHistory, error, historyLoading, historyError,
    execute, openRun, refreshHistory, reloadAgents, decide, clearError: () => setError(null),
  }
}
