import { createContext, useContext, useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { api, ApiError, sessionExpired } from './api'
import { BrandMark } from './Icon'
import { Splash } from './Setup'
import './Auth.css'

interface Account {
  username: string
  isOwner: boolean
  loggingOut: boolean
  regenerate: () => Promise<void>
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
  | { state: 'login'; message?: string; oauth?: { google: boolean; github: boolean } }
  | { state: 'signed-in'; username: string; isOwner: boolean }

function oauthErrorMessage(): string | undefined {
  try {
    const provider = new URLSearchParams(location.search).get('auth_error')
    if (!provider) return undefined
    if (provider === 'account_exists') return 'This email already has an account. Use your original sign-in method.'
    const label = provider === 'google' ? 'Google' : provider === 'github' ? 'GitHub' : 'That'
    return label + ' sign-in did not work. Try again or sign in with username and password.'
  } catch { return undefined }
}

function GoogleMark() {
  return <svg width="17" height="17" viewBox="0 0 48 48" aria-hidden="true">
    <path fill="#FFC107" d="M43.6 20.1H42V20H24v8h11.3C33.7 32.7 29.2 36 24 36c-6.6 0-12-5.4-12-12s5.4-12 12-12c3.1 0 5.9 1.2 8 3l5.7-5.7C34.3 6.1 29.3 4 24 4 13 4 4 13 4 24s9 20 20 20 20-9 20-20c0-1.3-.1-2.6-.4-3.9z"/>
    <path fill="#FF3D00" d="m6.3 14.7 6.6 4.8C14.7 15.1 19 12 24 12c3.1 0 5.9 1.2 8 3l5.7-5.7C34.3 6.1 29.3 4 24 4 16.3 4 9.7 8.3 6.3 14.7z"/>
    <path fill="#4CAF50" d="M24 44c5.2 0 9.9-2 13.4-5.2l-6.2-5.2C29.2 35.1 26.7 36 24 36c-5.2 0-9.6-3.3-11.3-8l-6.5 5C9.5 39.6 16.2 44 24 44z"/>
    <path fill="#1976D2" d="M43.6 20.1H42V20H24v8h11.3c-.8 2.2-2.2 4.2-4.1 5.6l6.2 5.2C36.9 39.2 44 34 44 24c0-1.3-.1-2.6-.4-3.9z"/>
  </svg>
}

function GitHubMark() {
  return <svg width="17" height="17" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true">
    <path d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27s1.36.09 2 .27c1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.01 8.01 0 0 0 16 8c0-4.42-3.58-8-8-8Z"/>
  </svg>
}

function SaveCode({ code, done }: { code: string; done: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  useEffect(() => { dialog.current?.showModal() }, [])
  return <dialog ref={dialog} className="auth-card recovery" aria-labelledby="save-title"
    onCancel={event => event.preventDefault()}>
    <h1 id="save-title">Save your recovery code now</h1>
    <p>This code is shown only once. Save it in a password manager. Anyone with it and your username can reset your password.</p>
    <code>{code}</code>
    <p>Any previous code has expired. If you lose both your password and this code, you cannot recover your account.</p>
    <button type="button" onClick={done}>I’ve saved my code</button>
  </dialog>
}

export function AuthGate({ children }: { children: ReactNode }) {
  const [gate, setGate] = useState<Gate>({ state: 'checking' })
  const [pending, setPending] = useState(false)
  const [mode, setMode] = useState<'signin' | 'signup' | 'recover'>('signin')
  const [code, setCode] = useState('')
  const recovering = mode === 'recover'
  const [logoutError, setLogoutError] = useState('')
  const [check, setCheck] = useState<{ reason: CheckReason }>({ reason: 'initial' })
  // Splash only on first load of this browser session, not every reload.
  const [splash, setSplash] = useState(() => {
    try { return !sessionStorage.getItem('hivora.splash.seen') } catch { return true }
  })
  useEffect(() => {
    if (!splash) return
    try { sessionStorage.setItem('hivora.splash.seen', '1') } catch { /* optional */ }
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    const timer = setTimeout(() => setSplash(false), reduced ? 500 : 1900)
    return () => clearTimeout(timer)
  }, [splash])

  function recheck(reason: CheckReason) {
    setCode('')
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
        setGate({ state: 'login', message: 'Please sign in again.', oauth: session.oauth })
      } else if (session.authenticated) {
        if (check.reason === 'logout') {
          setLogoutError('You are still signed in. Please try signing out again.')
        }
        setGate({ state: 'signed-in', username: session.username, isOwner: session.is_owner })
      } else {
        setGate({ state: 'login', message: oauthErrorMessage(), oauth: session.oauth })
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
    setGate(current => current.state === 'login' ? { state: 'login', oauth: current.oauth } : current)
    try {
      const username = String(form.get('username')).trim()
      const password = String(form.get('password'))
      if (mode !== 'signin' && password !== String(form.get('confirm'))) {
        setGate(current => ({ state: 'login', message: 'Passwords do not match.', oauth: current.state === 'login' ? current.oauth : undefined }))
        return
      }
      if (recovering) {
        setCode(await api.recover(username, String(form.get('code')).trim(), password, String(form.get('confirm'))))
        setMode('signin')
        setGate({ state: 'login', message: 'Password updated. Sign in with your new password.', oauth: gate.state === 'login' ? gate.oauth : undefined })
        return
      }
      const session = mode === 'signup'
        ? await api.signup(username, password)
        : await api.login(username, password)
      if (session.code) setCode(session.code)
      setMode('signin')
      if (session.authenticated) setGate({ state: 'signed-in', username: session.username, isOwner: session.is_owner })
    } catch (error) {
      if (error instanceof ApiError && error.status === 403) recheck('expired')
      else setGate(current => ({ state: 'login', message: describe(error), oauth: current.state === 'login' ? current.oauth : undefined }))
    } finally {
      setPending(false)
    }
  }

  async function regenerate() {
    if (pending || !window.confirm('Generate a new recovery code? Your previous code will stop working immediately.')) return
    setPending(true)
    setLogoutError('')
    try {
      setCode(await api.regenerate())
    } catch (error) {
      setLogoutError(describe(error))
    } finally {
      setPending(false)
    }
  }

  async function logout() {
    if (pending) return
    setPending(true)
    setLogoutError('')
    try {
      const session = await api.logout()
      setGate({ state: 'login', oauth: session.oauth })
    } catch {
      // The server may have ended the session even if the response was lost.
      // Confirm the current state without automatically submitting another POST.
      recheck('logout')
    } finally {
      setPending(false)
    }
  }

  if (splash) return <Splash />
  const notice = code && <SaveCode code={code} done={() => setCode('')} />
  if (gate.state === 'signed-in') {
    return <AuthContext.Provider value={{ username: gate.username, isOwner: gate.isOwner, loggingOut: pending, logout, regenerate }}>
      {notice}
      {logoutError && <div className="auth-warning" role="alert">
        {logoutError}
        <button type="button" onClick={() => setLogoutError('')}>Dismiss</button>
      </div>}
      {children}
    </AuthContext.Provider>
  }

  return <main className="auth-page">
    {notice}
    <section className="auth-card" aria-label="Hivora sign in">
      <div className="auth-brand"><BrandMark /> Hivora</div>
      {gate.state === 'checking' && <p role="status">Checking your session…</p>}
      {gate.state === 'error' && <>
        <p role="alert">{gate.message}</p>
        <button type="button" onClick={() => recheck(check.reason)}>Retry</button>
      </>}
      {gate.state === 'login' && <>
        <h1>{recovering ? 'Reset your password' : mode === 'signup' ? 'Create your workspace' : 'Sign in to your workspace'}</h1>
        {!recovering && <>
        <div className="oauth-buttons">
          <a className="oauth-button" href={gate.oauth?.google ? '/api/auth/oauth/google/start/' : undefined}
            role="link" aria-disabled={!gate.oauth?.google}>
            <GoogleMark /> Continue with Google
          </a>
          <a className="oauth-button" href={gate.oauth?.github ? '/api/auth/oauth/github/start/' : undefined}
            role="link" aria-disabled={!gate.oauth?.github}>
            <GitHubMark /> Continue with GitHub
          </a>
          <p className="oauth-note">
            Your first sign-in creates a private workspace.
            {(!gate.oauth?.google || !gate.oauth?.github) && <>
              {' '}{[!gate.oauth?.google && 'Google', !gate.oauth?.github && 'GitHub'].filter(Boolean).join(' and ')} sign-in
              is disabled because server setup is incomplete. Use your username and password below.
            </>}
          </p>
        </div>
        <div className="auth-divider" aria-hidden="true"><span>or</span></div>
        </>}
        <form key={mode} method="post" onSubmit={login}>
          <label>Username
            <input name="username" autoComplete="username" required disabled={pending}
              minLength={mode === 'signup' ? 3 : undefined}
              maxLength={mode === 'signup' ? 30 : undefined}
              pattern={mode === 'signup' ? '[A-Za-z0-9][A-Za-z0-9._\\-]{2,29}' : undefined}
              title={mode === 'signup' ? '3–30 characters: letters, numbers, dot, dash or underscore, starting with a letter or number.' : undefined} />
          </label>
          {recovering && <label>Recovery code
            <input name="code" autoComplete="off" spellCheck={false} required disabled={pending} />
          </label>}
          <label>{recovering ? 'New password' : 'Password'}
            <input name="password" type="password" required disabled={pending}
              autoComplete={mode !== 'signin' ? 'new-password' : 'current-password'}
              minLength={mode !== 'signin' ? 8 : undefined} />
          </label>
          {mode !== 'signin' && <>
            <label>Confirm password
              <input name="confirm" type="password" autoComplete="new-password" required disabled={pending} />
            </label>
            <p className="oauth-note">Username: 3–30 letters, numbers, dot, dash or underscore. Password: at least 8 characters, not a common or all-number password.</p>
          </>}
          {gate.message && <p role="alert">{gate.message}</p>}
          <button type="submit" disabled={pending}>
            {recovering ? (pending ? 'Resetting…' : 'Reset password') : pending
              ? (mode === 'signup' ? 'Creating account…' : 'Signing in…')
              : (mode === 'signup' ? 'Create account' : 'Sign in')}
          </button>
        </form>
        {mode === 'signin' && <p className="auth-switch">
          <button type="button" className="auth-switch-button" disabled={pending}
            onClick={() => { setMode('recover'); setGate({ state: 'login', oauth: gate.oauth }) }}>
            Forgot password?
          </button>
        </p>}
        <p className="auth-switch">
          {recovering ? '' : mode === 'signup' ? 'Already have an account? ' : 'New to Hivora? '}
          <button type="button" className="auth-switch-button" disabled={pending}
            onClick={() => {
              setMode(mode !== 'signin' ? 'signin' : 'signup')
              setGate(current => current.state === 'login'
                ? { state: 'login', oauth: current.oauth } : current)
            }}>
            {mode !== 'signin' ? 'Sign in' : 'Create account'}
          </button>
        </p>
      </>}
    </section>
  </main>
}
