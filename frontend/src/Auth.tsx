import { Skeleton } from './Skeleton'
import { createContext, useContext, useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { api, ApiError, sessionExpired } from './api'
import { BrandMark } from './Icon'
import { Splash } from './Setup'
import { Landing } from './Landing'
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
  if (!(error instanceof ApiError)) return 'Could not verify your session. Try again.'
  if (error.status >= 500) return 'The Hivora server is having trouble. Please try again in a moment.'
  if (error.status === 401) {
    return 'Invalid username or password. Check the spelling or reset your password. New here? Create an account below.'
  }
  return error.message
}

type AuthMode = 'home' | 'signin' | 'signup' | 'recover' | 'forgot'

function currentMode(): AuthMode {
  if (oauthErrorMessage()) return 'signin'
  const path = location.pathname.replace(/\/$/, '')
  if (path === '/signup') return 'signup'
  if (path === '/recover') return 'recover'
  if (path === '/forgot') return 'forgot'
  return path === '/signin' ? 'signin' : 'home'
}

type CheckReason = 'initial' | 'expired' | 'logout'

type Gate =
  | { state: 'checking' }
  | { state: 'error'; message: string }
  | { state: 'login'; message?: string; success?: boolean; oauth?: { google: boolean; github: boolean } }
  | {
      state: 'signed-in'; username: string; isOwner: boolean
      email: string | null; emailVerified: boolean
    }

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

function PasswordField({ label, confirm = false, creating, pending }: {
  label: string; confirm?: boolean; creating: boolean; pending: boolean
}) {
  const [visible, setVisible] = useState(false)
  const name = confirm ? 'confirm' : 'password'
  return <div className="password-field">
    <label htmlFor={name}>{label}</label>
    <div>
      <input id={name} name={name} type={visible ? 'text' : 'password'} required disabled={pending}
        autoComplete={creating ? 'new-password' : 'current-password'}
        minLength={creating && !confirm ? 8 : undefined} />
      <button type="button" className="password-toggle" disabled={pending}
        aria-label={`${visible ? 'Hide' : 'Show'} ${label.toLowerCase()}`}
        onClick={() => setVisible(!visible)}>
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor"
          strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M2 12Q12 -3 22 12Q12 27 2 12Z"/>
          <circle cx="12" cy="12" r="3"/>
          {visible && <path d="M3 3L21 21"/>}
        </svg>
      </button>
    </div>
  </div>
}

function SaveCode({ code, done }: { code: string; done: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  useEffect(() => { dialog.current?.showModal() }, [])
  return <dialog ref={dialog} className="auth-card recovery" aria-labelledby="save-title"
    onCancel={event => event.preventDefault()}>
    <h1 id="save-title">Save your recovery code now</h1>
    <p>This code is shown only once. Save it in a password manager. Anyone with it and your username can reset your password.</p>
    <code>{code}</code>
    <p>Any previous code has expired. If you lose both your password and this code, an email address on file is the only other way back in.</p>
    <button type="button" onClick={done}>I’ve saved my code</button>
  </dialog>
}

function SessionGate({ children }: { children: ReactNode }) {
  const [gate, setGate] = useState<Gate>({ state: 'checking' })
  const [pending, setPending] = useState(false)
  const [mode, setMode] = useState<AuthMode>(currentMode)
  const [code, setCode] = useState('')
  const recovering = mode === 'recover'
  const forgot = mode === 'forgot'
  const [logoutError, setLogoutError] = useState('')
  const [check, setCheck] = useState<{ reason: CheckReason }>({ reason: 'initial' })
  function navigate(next: AuthMode, replace = false) {
    const path = next === 'home' ? '/' : '/' + next
    window.history[replace ? 'replaceState' : 'pushState'](null, '', path)
    window.scrollTo(0, 0)
    setMode(next)
    setGate(value => value.state === 'login' ? { state: 'login', oauth: value.oauth } : value)
  }

  useEffect(() => {
    if (gate.state !== 'login') return
    function syncPath() {
      setMode(currentMode())
      setGate(value => value.state === 'login' ? { state: 'login', oauth: value.oauth } : value)
    }
    window.addEventListener('popstate', syncPath)
    return () => window.removeEventListener('popstate', syncPath)
  }, [gate.state])

  useEffect(() => {
    if (gate.state === 'signed-in' && currentMode() !== 'home') {
      window.history.replaceState(null, '', '/')
    }
  }, [gate.state])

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
        navigate('signin', true)
        setGate({ state: 'login', message: 'Please sign in again.', oauth: session.oauth })
      } else if (session.authenticated) {
        if (check.reason === 'logout') {
          setLogoutError('You are still signed in. Please try signing out again.')
        }
        setGate({
          state: 'signed-in', username: session.username, isOwner: session.is_owner,
          email: session.email, emailVerified: session.email_verified,
        })
      } else {
        if (check.reason === 'logout') navigate('signin', true)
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
      if (forgot) {
        const detail = await api.requestPasswordReset(
          String(form.get('identifier')).trim(),
        )
        setGate(current => ({
          state: 'login', message: detail, success: true,
          oauth: current.state === 'login' ? current.oauth : undefined,
        }))
        return
      }
      const username = String(form.get('username')).trim()
      const password = String(form.get('password'))
      if (mode !== 'signin' && password !== String(form.get('confirm'))) {
        setGate(current => ({ state: 'login', message: 'Passwords do not match.', oauth: current.state === 'login' ? current.oauth : undefined }))
        return
      }
      if (recovering) {
        setCode(await api.recover(username, String(form.get('code')).trim(), password, String(form.get('confirm'))))
        navigate('signin', true)
        setGate({ state: 'login', success: true, message: 'Password updated. Sign in with your new password.', oauth: gate.state === 'login' ? gate.oauth : undefined })
        return
      }
      const email = mode === 'signup' ? String(form.get('email') ?? '').trim() : ''
      const session = mode === 'signup'
        ? await api.signup(username, password, email || undefined)
        : await api.login(username, password)
      if (session.code) setCode(session.code)
      setMode('signin')
      if (session.authenticated) setGate({
        state: 'signed-in', username: session.username, isOwner: session.is_owner,
        email: session.email, emailVerified: session.email_verified,
      })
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
      navigate('signin', true)
      setGate({ state: 'login', oauth: session.oauth })
    } catch {
      // The server may have ended the session even if the response was lost.
      // Confirm the current state without automatically submitting another POST.
      recheck('logout')
    } finally {
      setPending(false)
    }
  }

  if (gate.state === 'checking' && check.reason === 'initial') return <Splash />
  if (gate.state === 'login' && mode === 'home' && !code) return <Landing onAuth={navigate} />
  const notice = code && <SaveCode code={code} done={() => setCode('')} />
  if (gate.state === 'signed-in') {
    return <AuthContext.Provider value={{ username: gate.username, isOwner: gate.isOwner, loggingOut: pending, logout, regenerate }}>
      {notice}
      {!gate.emailVerified && <EmailBanner email={gate.email} />}
      {logoutError && <div className="auth-warning" role="alert">
        {logoutError}
        <button type="button" onClick={() => setLogoutError('')}>Dismiss</button>
      </div>}
      {children}
    </AuthContext.Provider>
  }

  return <main className="auth-page">
    {notice}
    <section className="auth-card" aria-label="Hivora account">
      {gate.state === 'login' && <button type="button" className="auth-home"
        disabled={pending} onClick={() => navigate('home')}>← Back to home</button>}
      <div className="auth-brand"><BrandMark /> Hivora</div>
      {gate.state === 'checking' && <Skeleton label="Checking your session" />}
      {gate.state === 'error' && <>
        <p role="alert">{gate.message}</p>
        <button type="button" onClick={() => recheck(check.reason)}>Retry</button>
      </>}
      {gate.state === 'login' && <>
        <h1>{recovering || forgot ? 'Reset your password' : mode === 'signup' ? 'Create your workspace' : 'Sign in to your workspace'}</h1>
        {!recovering && !forgot && <>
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
          {forgot ? <>
            <label>Username or email
              <input name="identifier" autoComplete="username" spellCheck={false} required disabled={pending} />
            </label>
            <p className="oauth-note">We will email a reset link if the account has an email address on file. No email on file? Use your recovery code instead.</p>
          </> : <>
          <label>Username
            <input name="username" spellCheck={false} autoComplete="username" required disabled={pending}
              minLength={mode === 'signup' ? 3 : undefined}
              maxLength={mode === 'signup' ? 30 : undefined}
              pattern={mode === 'signup' ? '[A-Za-z0-9][A-Za-z0-9._\\-]{2,29}' : undefined}
              title={mode === 'signup' ? 'Use 3–30 letters, numbers, dots, dashes or underscores. Start with a letter or number.' : undefined} />
          </label>
          {mode === 'signup' &&
            <label>Email
              <input name="email" type="email" autoComplete="email" spellCheck={false} required disabled={pending} />
            </label>}
          {recovering && <label>Recovery code
            <input name="code" autoComplete="off" spellCheck={false} required disabled={pending} />
          </label>}
          <PasswordField label={recovering ? 'New password' : 'Password'} creating={mode !== 'signin'} pending={pending} />
          {mode !== 'signin' && <>
            <PasswordField label="Confirm password" confirm creating pending={pending} />
            <p className="oauth-note">
              {!recovering && 'Choose a username with 3–30 letters, numbers, dots, dashes or underscores. '}
              Use at least 8 characters and avoid common or all-number passwords.
              {mode === 'signup' && ' We will email you a verification link; your email also lets you reset a forgotten password.'}
            </p>
          </>}
          </>}
          {gate.message && <p role={gate.success ? 'status' : 'alert'}>{gate.message}</p>}
          <button type="submit" disabled={pending}>
            {forgot ? (pending ? 'Sending…' : 'Email me a reset link')
              : recovering ? (pending ? 'Resetting…' : 'Reset password') : pending
              ? (mode === 'signup' ? 'Creating account…' : 'Signing in…')
              : (mode === 'signup' ? 'Create account' : 'Sign in')}
          </button>
        </form>
        {mode === 'signin' && <p className="auth-switch">
          <button type="button" className="auth-switch-button" disabled={pending}
            onClick={() => navigate('forgot')}>
            Forgot password?
          </button>
        </p>}
        {(forgot || recovering) && <p className="auth-switch">
          <button type="button" className="auth-switch-button" disabled={pending}
            onClick={() => navigate(forgot ? 'recover' : 'forgot')}>
            {forgot ? 'Use your recovery code instead' : 'Email me a reset link instead'}
          </button>
        </p>}
        <p className="auth-switch">
          {recovering || forgot ? 'Remembered it? ' : mode === 'signup' ? 'Already have an account? ' : 'New to Hivora? '}
          <button type="button" className="auth-switch-button" disabled={pending}
            onClick={() => navigate(mode !== 'signin' ? 'signin' : 'signup')}>
            {mode !== 'signin' ? 'Sign in' : 'Create account'}
          </button>
        </p>
      </>}
    </section>
  </main>
}

function EmailBanner({ email }: { email: string | null }) {
  const [dismissed, setDismissed] = useState(() => {
    try { return !!sessionStorage.getItem('hivora.email-banner.dismissed') }
    catch { return false }
  })
  const [message, setMessage] = useState('')
  const [pending, setPending] = useState(false)
  const [done, setDone] = useState(false)
  if (dismissed || done) return null

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (pending) return
    const value = String(new FormData(event.currentTarget).get('email') ?? '').trim()
    setPending(true)
    try {
      const result = await api.resendVerification(value || undefined)
      setMessage(result.detail)
      if (result.email_verified) setDone(true)
    } catch (error) {
      setMessage(describe(error))
    } finally {
      setPending(false)
    }
  }

  return <div className="email-banner" role="status">
    <form onSubmit={submit}>
      <span>{email
        ? 'Verify your email so you can reset your password if you forget it.'
        : 'Add an email so you can reset your password if you forget it.'}</span>
      <input name="email" type="email" autoComplete="email" required={!email}
        defaultValue={email ?? ''} placeholder="you@example.com"
        aria-label="Email address" disabled={pending} />
      <button type="submit" disabled={pending}>
        {pending ? 'Sending…' : email ? 'Resend verification' : 'Add email'}
      </button>
      <button type="button" disabled={pending} onClick={() => {
        try { sessionStorage.setItem('hivora.email-banner.dismissed', '1') } catch { /* optional */ }
        setDismissed(true)
      }}>Dismiss</button>
      {message && <span>{message}</span>}
    </form>
  </div>
}

function AccountAction({ kind }: { kind: 'reset' | 'verify' }) {
  const token = new URLSearchParams(location.search).get('token') ?? ''
  const [state, setState] = useState<'working' | 'form' | 'done' | 'error'>(
    token ? (kind === 'verify' ? 'working' : 'form') : 'error',
  )
  const [message, setMessage] = useState(
    token ? '' : 'This link is missing its token. Request a new one from the sign-in page.',
  )
  const [pending, setPending] = useState(false)

  useEffect(() => {
    if (kind !== 'verify' || !token) return
    let cancelled = false
    // Prime the CSRF token, then spend the verification token.
    void api.session()
      .then(() => api.verifyEmail(token))
      .then(detail => { if (!cancelled) { setMessage(detail); setState('done') } })
      .catch(error => {
        if (!cancelled) { setMessage(describe(error)); setState('error') }
      })
    return () => { cancelled = true }
  }, [kind, token])

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (pending) return
    const form = new FormData(event.currentTarget)
    const password = String(form.get('password'))
    if (password !== String(form.get('confirm'))) {
      setMessage('Passwords do not match.')
      return
    }
    setPending(true)
    try {
      await api.session()
      setMessage(await api.confirmPasswordReset(token, password))
      setState('done')
    } catch (error) {
      setMessage(describe(error))
    } finally {
      setPending(false)
    }
  }

  return <main className="auth-page">
    <section className="auth-card" aria-label={kind === 'reset' ? 'Reset password' : 'Verify email'}>
      <div className="auth-brand"><BrandMark /> Hivora</div>
      <h1>{kind === 'reset' ? 'Choose a new password' : 'Verify your email'}</h1>
      {state === 'working' && <p role="status">Verifying…</p>}
      {state === 'form' && <form method="post" onSubmit={submit}>
        <PasswordField label="New password" creating pending={pending} />
        <PasswordField label="Confirm password" confirm creating pending={pending} />
        {message && <p role="alert">{message}</p>}
        <button type="submit" disabled={pending}>
          {pending ? 'Updating…' : 'Update password'}
        </button>
      </form>}
      {(state === 'done' || state === 'error') && <>
        <p role={state === 'error' ? 'alert' : 'status'}>{message}</p>
        <p className="auth-switch"><a href="/signin">Go to sign in</a></p>
      </>}
    </section>
  </main>
}

export function AuthGate({ children }: { children: ReactNode }) {
  // Emailed links land on these paths; handle them before the session gate
  // so they work whether or not the visitor is signed in.
  if (location.pathname === '/reset-password') return <AccountAction kind="reset" />
  if (location.pathname === '/verify-email') return <AccountAction kind="verify" />
  return <SessionGate>{children}</SessionGate>
}
