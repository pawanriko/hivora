import { useCallback, useEffect, useRef, useState } from 'react'
import { emptyLimits, limitsFrom, parseLimits } from './RunLimits'
import { api, ApiError, type Decision } from './api'
import type { Agent, ManagedAgent, RunDetail, RunSummary } from './types'

function message(error: unknown): string {
  return error instanceof Error ? error.message : 'Something went wrong with the request.'
}

type ActiveRequest = { controller: AbortController; kind: 'open' | 'write' }
type AgentData = Omit<ManagedAgent, 'id'>
type AgentChanges = Partial<Omit<AgentData, 'slug'>>

export function useWorkflow(watchRun: boolean) {
  const [agents, setAgents] = useState<Agent[]>([])
  const [managedAgents, setManagedAgents] = useState<ManagedAgent[]>([])
  const [agentsLoading, setAgentsLoading] = useState(false)
  const [agentError, setAgentError] = useState<string | null>(null)
  const [run, setRun] = useState<RunDetail | null>(null)
  const [runs, setRuns] = useState<RunSummary[]>([])
  const [limits, setLimits] = useState(emptyLimits)
  const [goal, setGoal] = useState('Build a Django REST API for a habit tracker and review the code.')
  const [busy, setBusy] = useState(false)
  const [opening, setOpening] = useState(false)
  const [loading, setLoading] = useState(true)
  const [catalogue, setCatalogue] = useState<'loading' | 'ready' | 'error'>('loading')
  const [hasMore, setHasMore] = useState(false)
  const [historyOffset, setHistoryOffset] = useState(0)
  const [search, setSearch] = useState('')
  const [statusFilter, setStatusFilter] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [errorCode, setErrorCode] = useState<string | null>(null)
  const [historyLoading, setHistoryLoading] = useState(true)
  const [historyError, setHistoryError] = useState<string | null>(null)
  const roster = useRef<AbortController | null>(null)
  const managed = useRef<AbortController | null>(null)
  const history = useRef<AbortController | null>(null)
  const current = useRef<ActiveRequest | null>(null)

  const refreshHistory = useCallback(async () => {
    history.current?.abort()
    const controller = new AbortController()
    history.current = controller
    setHistoryLoading(true)
    setHistoryError(null)
    try {
      const items = await api.runs(controller.signal, 0, search.trim(), statusFilter)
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
  }, [search, statusFilter])

  async function loadMoreHistory() {
    if (historyLoading || !hasMore) return
    history.current?.abort()
    const controller = new AbortController()
    history.current = controller
    setHistoryLoading(true)
    setHistoryError(null)
    try {
      const items = await api.runs(controller.signal, historyOffset, search.trim(), statusFilter)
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

  const reloadManagedAgents = useCallback(async () => {
    managed.current?.abort()
    const controller = new AbortController()
    managed.current = controller
    setAgentsLoading(true)
    setAgentError(null)
    try {
      const items = await api.managedAgents(controller.signal)
      if (!controller.signal.aborted) setManagedAgents(items)
    } catch (err) {
      if (!controller.signal.aborted) setAgentError(message(err))
    } finally {
      if (!controller.signal.aborted) setAgentsLoading(false)
    }
  }, [])

  useEffect(() => {
    void reloadAgents()
    return () => {
      roster.current?.abort()
      managed.current?.abort()
      current.current?.controller.abort()
    }
  }, [reloadAgents])

  useEffect(() => {
    history.current?.abort()
    setHistoryLoading(true)
    const timer = setTimeout(() => void refreshHistory(), search ? 250 : 0)
    return () => { clearTimeout(timer); history.current?.abort() }
  }, [refreshHistory, search])

  const latestHistory = useRef(refreshHistory)
  useEffect(() => { latestHistory.current = refreshHistory }, [refreshHistory])
  const activeId = run && (run.status === 'queued' || run.status === 'running') ? run.id : null
  useEffect(() => {
    if (activeId === null || busy || !watchRun) return
    const controller = new AbortController()
    const { signal } = controller
    let timer: ReturnType<typeof setTimeout>
    let cursor = ''
    let fallback = false
    let failures = 0
    let readError = ''
    const poll = async () => {
      if (signal.aborted || current.current) return
      try {
        let updated: RunDetail | null
        if (fallback) {
          updated = await api.run(activeId, signal)
        } else {
          const event = await api.events(activeId, cursor, signal)
          cursor = event.cursor
          updated = event.run
        }
        if (signal.aborted || current.current) return
        failures = 0
        if (readError) {
          const recovered = readError
          readError = ''
          setError(previous => previous === recovered ? null : previous)
        }
        if (updated) {
          setRun(updated)
          if (['done', 'failed', 'paused'].includes(updated.status)) {
            void latestHistory.current()
            return
          }
        }
        // One in-flight read. A short gap also bounds a server returning
        // repeated empty responses instead of holding the cursor open.
        timer = setTimeout(poll, fallback ? 1500 : updated ? 100 : 750)
      } catch (err) {
        if (signal.aborted || current.current) return
        if (err instanceof ApiError && [401, 403].includes(err.status)) return
        if (!fallback) {
          fallback = true
          timer = setTimeout(poll, 1500)
        } else if (err instanceof ApiError && err.status === 404) {
          setError(message(err) + ' Reopen the run from Executions to resume updates.')
        } else {
          // Render can briefly return a gateway error on spin-up. Retry only
          // the read, keeping the last snapshot and never resubmitting work.
          readError = message(err) + ' Reconnecting to run updates…'
          setError(readError)
          failures++
          timer = setTimeout(poll, Math.min(1500 * 2 ** Math.min(failures - 1, 2), 5000))
        }
      }
    }
    void poll()
    return () => { clearTimeout(timer); controller.abort() }
  }, [activeId, busy, watchRun])

  async function perform(kind: ActiveRequest['kind'], work: (signal: AbortSignal) => Promise<void>) {
    if (current.current?.kind === 'write') return false
    current.current?.controller.abort()
    const controller = new AbortController()
    current.current = { kind, controller }
    // Opening a saved run is a read: it must not flip the Execute
    // button into its disabled "Executing…" state.
    setOpening(kind === 'open')
    if (kind === 'write') setBusy(true)
    setError(null); setErrorCode(null)
    try {
      await work(controller.signal)
      return !controller.signal.aborted
    } catch (err) {
      if (!controller.signal.aborted) {
        setError(message(err))
        setErrorCode(err instanceof ApiError ? err.code ?? null : null)
      }
      return false
    } finally {
      if (!controller.signal.aborted) {
        current.current = null
        setOpening(false)
        if (kind === 'write') setBusy(false)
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
      const created = await api.createRun(text, signal, parseLimits(limits))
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
      setLimits(limitsFrom(selected))
    })
  }

  async function rerun(id: number): Promise<RunDetail | null> {
    let result: RunDetail | null = null
    const ok = await perform('write', async signal => {
      const created = await api.rerun(id, signal)
      if (signal.aborted) return
      result = created
      setRun(created)
      setGoal(created.goal)
      setLimits(limitsFrom(created))
      void refreshHistory()
    })
    return ok ? result : null
  }

  async function deleteRun(id: number): Promise<boolean> {
    return perform('write', async signal => {
      await api.deleteRun(id, signal)
      if (signal.aborted) return
      setRun(previous => previous?.id === id ? null : previous)
      void refreshHistory()
    })
  }

  async function saveAgent(data: AgentData, originalSlug?: string, changes?: AgentChanges): Promise<ManagedAgent | null> {
    let result: ManagedAgent | null = null
    const ok = await perform('write', async signal => {
      const { slug, ...fields } = data
      const saved = originalSlug
        ? await api.updateAgent(originalSlug, changes ?? fields, signal)
        : await api.createAgent({ ...fields, slug }, signal)
      if (signal.aborted) return
      result = saved
      setManagedAgents(previous => [...previous.filter(item => item.slug !== saved.slug), saved]
        .sort((a, b) => a.sort_order - b.sort_order || a.id - b.id))
      void reloadAgents()
    })
    return ok ? result : null
  }

  async function retryStep(taskId: number) {
    if (!run || run.status !== 'failed' || !run.tasks.some(task => task.id === taskId && task.retryable)) return
    await perform('write', async signal => {
      const updated = await api.retryStep(run.id, taskId, signal)
      if (signal.aborted) return
      setRun(updated)
      void refreshHistory()
    })
  }

  async function decide(id: number, action: Decision, instruction?: string): Promise<void> {
    const approval = run?.approvals.find(item => item.id === id && item.status === 'pending')
    if (!run || !approval) return
    await perform('write', async signal => {
      try {
        const updated = await api.decide(id, action, signal, instruction)
        if (signal.aborted) return
        if (updated.run !== run.id || updated.task_id !== approval.task_id) throw new ApiError(200, 'Unexpected approval response. Reopen the execution to verify its decision.')
        setRun(previous => previous?.id === run.id
          ? { ...previous, approvals: previous.approvals.map(item => item.id === id ? updated : item) }
          : previous)
        if (approval.task_id != null) {
          const fresh = await api.run(run.id, signal)
          if (!signal.aborted) {
            setRun(fresh)
            void refreshHistory()
          }
        }
      } catch (err) {
        if (err instanceof ApiError && err.status === 409 && !signal.aborted) {
          const fresh = await api.run(run.id, signal)
          if (!signal.aborted) setRun(fresh)
        }
        throw err
      }
    })
  }

  return {
    agents, managedAgents, agentsLoading, agentError, reloadManagedAgents, saveAgent,
    run, runs, goal, setGoal, limits, setLimits, retryStep, busy, opening, loading, catalogue, hasMore, loadMoreHistory, error,
    historyLoading, historyError, search, setSearch, statusFilter, setStatusFilter,
    execute, openRun, rerun, deleteRun, refreshHistory, reloadAgents, decide, errorCode,
    clearError: () => { setError(null); setErrorCode(null) },
  }
}
