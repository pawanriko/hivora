import { createContext, useContext, useEffect, useState, type FormEvent, type ReactNode } from 'react'
import { api, ApiError, sessionExpired } from './api'
import { BrandMark } from './Icon'
import './Auth.css'

interface Account {
  username: string
  loggingOut: boolean
  logout: () => Promise<void>
}

const AuthContext = createContext<Account | null>(null)

export function useAuth() {
  const value = useContext(AuthContext)
  if (!value) throw new Error('Account controls need a signed-in session.')
  return value
}

function describe(error: unknown) {
  return error instanceof ApiError ? error.message : 'Could not verify your session. Try again.'
}

type CheckReason = 'initial' | 'expired' | 'logout'

type Gate =
  | { state: 'checking' }
  | { state: 'error'; message: string }
  | { state: 'login'; message?: string }
  | { state: 'signed-in'; username: string }

export function AuthGate({ children }: { children: ReactNode }) {
  const [gate, setGate] = useState<Gate>({ state: 'checking' })
  const [pending, setPending] = useState(false)
  const [logoutError, setLogoutError] = useState('')
  const [check, setCheck] = useState<{ reason: CheckReason }>({ reason: 'initial' })

  function recheck(reason: CheckReason) {
    setGate({ state: 'checking' })
    setLogoutError('')
    setCheck({ reason })
  }

  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    const expired = () => recheck('expired')
    window.addEventListener(sessionExpired, expired)
    void api.session(signal).then(session => {
      if (signal.aborted) return
      // A refused request must never automatically replay a write or loop
      // through the protected endpoints on a stale session.
      if (check.reason === 'expired') {
        setGate({ state: 'login', message: 'Please sign in again.' })
      } else if (session.authenticated) {
        if (check.reason === 'logout') {
          setLogoutError('You are still signed in. Please try signing out again.')
        }
        setGate({ state: 'signed-in', username: session.username })
      } else {
        setGate({ state: 'login' })
      }
    }).catch(error => {
      const warning = check.reason === 'logout' ? 'Sign out was not confirmed. ' : ''
      if (!signal.aborted) setGate({ state: 'error', message: warning + describe(error) })
    })
    return () => {
      controller.abort()
      window.removeEventListener(sessionExpired, expired)
    }
  }, [check])

  async function login(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (pending) return
    const form = new FormData(event.currentTarget)
    setPending(true)
    setGate({ state: 'login' })
    try {
      const session = await api.login(String(form.get('username')).trim(), String(form.get('password')))
      if (session.authenticated) setGate({ state: 'signed-in', username: session.username })
    } catch (error) {
      if (error instanceof ApiError && error.status === 403) recheck('expired')
      else setGate({ state: 'login', message: describe(error) })
    } finally {
      setPending(false)
    }
  }

  async function logout() {
    if (pending) return
    setPending(true)
    setLogoutError('')
    try {
      await api.logout()
      setGate({ state: 'login' })
    } catch {
      // The server may have ended the session even if the response was lost.
      // Confirm the current state without automatically submitting another POST.
      recheck('logout')
    } finally {
      setPending(false)
    }
  }

  if (gate.state === 'signed-in') {
    return <AuthContext.Provider value={{ username: gate.username, loggingOut: pending, logout }}>
      {logoutError && <div className="auth-warning" role="alert">
        {logoutError}
        <button type="button" onClick={() => setLogoutError('')}>Dismiss</button>
      </div>}
      {children}
    </AuthContext.Provider>
  }

  return <main className="auth-page">
    <section className="auth-card" aria-label="Hivora sign in">
      <div className="auth-brand"><BrandMark /> Hivora</div>
      {gate.state === 'checking' && <p role="status">Checking your session…</p>}
      {gate.state === 'error' && <>
        <p role="alert">{gate.message}</p>
        <button type="button" onClick={() => recheck(check.reason)}>Retry</button>
      </>}
      {gate.state === 'login' && <>
        <h1>Sign in to your workspace</h1>
        <form method="post" onSubmit={login}>
          <label>Username
            <input name="username" autoComplete="username" required disabled={pending} />
          </label>
          <label>Password
            <input name="password" type="password" autoComplete="current-password" required disabled={pending} />
          </label>
          {gate.message && <p role="alert">{gate.message}</p>}
          <button type="submit" disabled={pending}>{pending ? 'Signing in…' : 'Sign in'}</button>
        </form>
      </>}
    </section>
  </main>
}
