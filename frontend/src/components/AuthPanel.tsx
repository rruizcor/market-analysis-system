/** Sign in or create an account. */
import { useState } from 'react'

import { ApiError } from '../api/client'
import { useAuth } from '../auth/AuthContext'

export function AuthPanel() {
  const { signIn, signUp } = useAuth()
  const [mode, setMode] = useState<'signin' | 'signup'>('signup')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [displayName, setDisplayName] = useState('')
  const [alsoSell, setAlsoSell] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const isSignUp = mode === 'signup'

  async function submit(event: React.FormEvent) {
    event.preventDefault()
    setError(null)
    setBusy(true)
    try {
      if (isSignUp) {
        await signUp({
          email,
          password,
          display_name: displayName || email.split('@')[0] || 'Shopper',
          roles: alsoSell ? ['buyer', 'seller'] : ['buyer'],
        })
      } else {
        await signIn(email, password)
      }
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : 'Something went wrong')
    } finally {
      setBusy(false)
    }
  }

  const field =
    'w-full rounded-lg border border-black/10 bg-[#fdfdfc] px-3 py-2 text-sm text-ink placeholder:text-ink-faint/60 focus:border-sage-500 focus:outline-none focus:ring-1 focus:ring-sage-500'

  return (
    <div className="mx-auto max-w-sm">
      <div className="rounded-2xl border border-black/[0.07] bg-white p-6 shadow-[0_1px_3px_rgba(0,0,0,0.04)]">
        <h2 className="text-lg font-medium text-ink">
          {isSignUp ? 'Create an account' : 'Welcome back'}
        </h2>
        <p className="mt-1 text-xs text-ink-faint">
          {isSignUp
            ? 'To search marketplaces and save what you are looking for.'
            : 'Sign in to pick up where you left off.'}
        </p>

        <form onSubmit={submit} className="mt-5 grid gap-3">
          <input
            type="email"
            required
            data-testid="email"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            placeholder="you@example.com"
            className={field}
          />
          {isSignUp && (
            <input
              type="text"
              data-testid="display-name"
              value={displayName}
              onChange={(event) => setDisplayName(event.target.value)}
              placeholder="Display name"
              className={field}
            />
          )}
          <input
            type="password"
            required
            data-testid="password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            placeholder={isSignUp ? 'At least 10 characters' : 'Password'}
            className={field}
          />

          {isSignUp && (
            <label className="flex items-center gap-2 text-xs text-ink-soft">
              <input
                type="checkbox"
                data-testid="also-sell"
                checked={alsoSell}
                onChange={(event) => setAlsoSell(event.target.checked)}
                className="rounded border-black/20 text-sage-500 focus:ring-sage-500"
              />
              I also resell — let me bid on other buyers' requests
            </label>
          )}

          {error && (
            <p
              data-testid="auth-error"
              className="rounded-lg bg-red-50 px-3 py-2 text-xs text-red-700"
            >
              {error}
            </p>
          )}

          <button
            type="submit"
            data-testid="auth-submit"
            disabled={busy}
            className="rounded-lg bg-ink px-4 py-2.5 text-sm font-medium text-white transition disabled:bg-ink/25"
          >
            {busy ? 'Working…' : isSignUp ? 'Create account' : 'Sign in'}
          </button>
        </form>

        <button
          type="button"
          data-testid="toggle-mode"
          onClick={() => {
            setMode(isSignUp ? 'signin' : 'signup')
            setError(null)
          }}
          className="mt-4 w-full text-center text-xs text-ink-soft hover:text-ink"
        >
          {isSignUp ? 'Already have an account? Sign in' : 'New here? Create an account'}
        </button>
      </div>
    </div>
  )
}
