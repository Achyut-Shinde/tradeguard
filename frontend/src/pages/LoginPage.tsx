import { useState, type FormEvent } from 'react'
import { motion, useReducedMotion } from 'motion/react'
import { AlertCircle, Eye, EyeOff, Moon, Sun } from 'lucide-react'
import { api, ApiError, type Account } from '../lib/api'
import { useTheme } from '../hooks/useTheme'
import { Mark } from '../components/Sidebar'
import { Button } from '../components/ui/Button'

const EASE = [0.22, 1, 0.36, 1] as const

/** A supplier traced up two owners to a listed party: the idea of the product in one picture. */
function OwnershipTrace() {
  const reduced = useReducedMotion()
  const draw = (delay: number) =>
    reduced
      ? {}
      : {
          initial: { pathLength: 0, opacity: 0 },
          animate: { pathLength: 1, opacity: 1 },
          transition: { duration: 0.7, delay, ease: EASE },
        }
  const appear = (delay: number) =>
    reduced
      ? {}
      : {
          initial: { opacity: 0, scale: 0.6 },
          animate: { opacity: 1, scale: 1 },
          transition: { duration: 0.3, delay },
        }
  return (
    <svg className="login-trace" viewBox="0 0 440 210" fill="none" aria-hidden="true">
      <motion.path
        d="M60 170 C 120 170, 140 100, 200 100"
        stroke="var(--line-strong)"
        strokeWidth="1.2"
        {...draw(0.3)}
      />
      <motion.path
        d="M60 170 C 140 170, 180 165, 250 165"
        stroke="var(--line-strong)"
        strokeWidth="1.2"
        {...draw(0.45)}
      />
      <motion.path
        d="M200 100 C 260 100, 290 40, 360 40"
        stroke="var(--blocked)"
        strokeWidth="1.4"
        {...draw(0.9)}
      />
      <motion.g {...appear(0.1)}>
        <circle cx="60" cy="170" r="9" fill="var(--bg)" stroke="var(--accent)" strokeWidth="1.5" />
        <circle cx="60" cy="170" r="3.5" fill="var(--accent)" />
        <text x="60" y="200" className="login-trace-label" textAnchor="middle">
          SUPPLIER
        </text>
      </motion.g>
      <motion.g {...appear(0.75)}>
        <circle cx="200" cy="100" r="6" fill="var(--text-muted)" />
        <text x="200" y="82" className="login-trace-label" textAnchor="middle">
          OWNER · 60%
        </text>
      </motion.g>
      <motion.g {...appear(0.85)}>
        <circle cx="250" cy="165" r="6" fill="var(--text-faint)" />
        <text x="250" y="192" className="login-trace-label" textAnchor="middle">
          OWNER · 25%
        </text>
      </motion.g>
      <motion.g {...appear(1.5)}>
        <circle cx="360" cy="40" r="13" fill="var(--blocked-soft)" />
        <circle cx="360" cy="40" r="6.5" fill="var(--blocked)" />
        <text x="360" y="76" className="login-trace-label is-blocked" textAnchor="middle">
          LISTED
        </text>
      </motion.g>
    </svg>
  )
}

export default function LoginPage({ onSignedIn }: { onSignedIn: (account: Account) => void }) {
  const reduced = useReducedMotion()
  const { theme, setTheme } = useTheme()
  const [email, setEmail] = useState(''),
    [password, setPassword] = useState(''),
    [show, setShow] = useState(false),
    [busy, setBusy] = useState(false),
    [error, setError] = useState('')

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (!email.trim() || !password) {
      setError('Enter your email and password.')
      return
    }
    setBusy(true)
    setError('')
    try {
      onSignedIn(await api.login(email.trim(), password))
    } catch (e) {
      setPassword('')
      setError(
        e instanceof ApiError && (e.status === 401 || e.status === 429)
          ? e.message
          : 'Sign-in is unavailable right now. Please try again.',
      )
    } finally {
      setBusy(false)
    }
  }

  const rise = (delay: number) =>
    reduced
      ? {}
      : {
          initial: { opacity: 0, y: 8 },
          animate: { opacity: 1, y: 0 },
          transition: { duration: 0.22, delay, ease: EASE },
        }

  return (
    <div className="login-page">
      <div className="film-grain" aria-hidden="true" />
      <header className="login-top">
        <div className="flex items-center gap-2 text-accent">
          <Mark />
          <span className="wordmark text-text">TradeGuard</span>
        </div>
        <Button
          variant="icon"
          aria-label={theme === 'dark' ? 'Light theme' : 'Dark theme'}
          onClick={() => setTheme(theme === 'dark' ? 'light' : 'dark')}
        >
          {theme === 'dark' ? <Sun size={17} /> : <Moon size={17} />}
        </Button>
      </header>

      <main className="login-grid">
        <section className="login-story">
          <motion.div className="eyebrow hero-eyebrow" {...rise(0)}>
            <span className="live-dot" /> Ownership &amp; sanctions intelligence
          </motion.div>
          <motion.h1 className="login-title" {...rise(0.05)}>
            Every supplier, traced to its <span className="hero-accent">owners.</span>
          </motion.h1>
          <motion.p className="login-subtitle" {...rise(0.1)}>
            Check who really stands behind a company before the payment goes out.
          </motion.p>
          <OwnershipTrace />
        </section>

        <motion.section className="login-card" aria-labelledby="sign-in-title" {...rise(0.08)}>
          <div className="eyebrow">Secure access</div>
          <h2 id="sign-in-title" className="login-card-title">
            Sign in
          </h2>
          <form className="mt-7" onSubmit={submit} noValidate>
            <label className="login-label" htmlFor="login-email">
              Email
            </label>
            <input
              id="login-email"
              name="username"
              type="email"
              inputMode="email"
              autoComplete="username"
              autoCapitalize="none"
              spellCheck={false}
              autoFocus
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              aria-invalid={!!error}
              className="login-input"
            />
            <label className="login-label mt-5" htmlFor="login-password">
              Password
            </label>
            <div className="relative">
              <input
                id="login-password"
                name="password"
                type={show ? 'text' : 'password'}
                autoComplete="current-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                aria-invalid={!!error}
                className="login-input pr-11"
              />
              <button
                type="button"
                className="login-reveal"
                aria-label={show ? 'Hide password' : 'Show password'}
                aria-pressed={show}
                onClick={() => setShow(!show)}
              >
                {show ? <EyeOff size={17} /> : <Eye size={17} />}
              </button>
            </div>
            <div className="login-error" role="alert" aria-live="assertive">
              {error && (
                <>
                  <AlertCircle size={15} />
                  {error}
                </>
              )}
            </div>
            <Button type="submit" variant="primary" className="shine-button login-submit" disabled={busy}>
              {busy ? 'Signing in…' : 'Sign in'}
            </Button>
          </form>
          <p className="login-note">Access is managed by your administrator.</p>
        </motion.section>
      </main>
    </div>
  )
}
