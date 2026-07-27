import { useCallback, useState } from 'react'

import { ApiError, api } from './api/client'
import { AuthProvider, useAuth, useSessionExpiryHandler } from './auth/AuthContext'
import { AuthPanel } from './components/AuthPanel'
import { ConnectorNotice, sharedConnectorErrors } from './components/ConnectorNotice'
import { ImportPanel } from './components/ImportPanel'
import { ItemResults } from './components/ItemResults'
import { SellerDesk } from './components/SellerDesk'
import { formatMoney } from './format'
import type { ImportSource, WishlistSourcingResponse } from './types'

function Header({
  mode,
  onModeChange,
}: {
  mode: Mode
  onModeChange: (next: Mode) => void
}) {
  const { user, signOut } = useAuth()
  const canBuy = user?.roles.includes('buyer') ?? false
  const canSell = user?.roles.includes('seller') ?? false
  const showSwitcher = canBuy && canSell

  return (
    <header className="border-b border-black/[0.06] bg-white/70 backdrop-blur">
      <div className="mx-auto flex max-w-3xl items-center justify-between px-5 py-3">
        <div>
          <h1 className="text-sm font-semibold tracking-tight text-ink">Rewear</h1>
          <p className="text-[11px] text-ink-faint">Secondhand sourcing</p>
        </div>
        {user && (
          <div className="flex items-center gap-3">
            {showSwitcher && (
              <div className="flex gap-0.5 rounded-lg bg-[#f4f3f0] p-0.5">
                <button
                  type="button"
                  data-testid="mode-buy"
                  onClick={() => onModeChange('buy')}
                  className={`rounded-md px-2.5 py-1 text-xs font-medium transition ${
                    mode === 'buy' ? 'bg-white text-ink shadow-sm' : 'text-ink-soft'
                  }`}
                >
                  Buy
                </button>
                <button
                  type="button"
                  data-testid="mode-sell"
                  onClick={() => onModeChange('sell')}
                  className={`rounded-md px-2.5 py-1 text-xs font-medium transition ${
                    mode === 'sell' ? 'bg-white text-ink shadow-sm' : 'text-ink-soft'
                  }`}
                >
                  Sell
                </button>
              </div>
            )}
            <span className="text-xs text-ink-soft" data-testid="current-user">
              {user.display_name}
              <span className="ml-1.5 text-ink-faint">{user.roles.join(' · ')}</span>
            </span>
            <button
              type="button"
              data-testid="sign-out"
              onClick={signOut}
              className="rounded-md px-2 py-1 text-xs text-ink-soft hover:bg-black/[0.04] hover:text-ink"
            >
              Sign out
            </button>
          </div>
        )}
      </div>
    </header>
  )
}

/** Total savings across every item, so the value is visible at a glance. */
function SavingsSummary({ response }: { response: WishlistSourcingResponse }) {
  const best = response.sourcing.items
    .map((item) => item.results[0])
    .filter((entry): entry is NonNullable<typeof entry> => Boolean(entry))

  const saved = best.reduce((total, entry) => total + (entry.savings_vs_reference?.amount_cents ?? 0), 0)
  if (best.length === 0) return null

  return (
    <div className="mb-5 rounded-xl bg-sage-50 px-4 py-3 ring-1 ring-sage-100">
      <p className="text-sm text-sage-700">
        Found buy options for <strong>{best.length}</strong> of{' '}
        <strong>{response.sourcing.items.length}</strong>{' '}
        {response.sourcing.items.length === 1 ? 'item' : 'items'}
        {saved > 0 && (
          <>
            {' '}— saving{' '}
            <strong data-testid="total-savings">
              {formatMoney({ amount_cents: saved, currency: 'USD' })}
            </strong>{' '}
            against listed prices
          </>
        )}
        .
      </p>
    </div>
  )
}

function ResultsSkeleton() {
  return (
    <div data-testid="loading" className="grid gap-2.5">
      {[0, 1, 2].map((index) => (
        <div
          key={index}
          className="h-28 animate-pulse rounded-xl border border-black/[0.05] bg-white/60"
        />
      ))}
      <p className="text-center text-xs text-ink-faint">
        Searching marketplaces — each source has its own time budget.
      </p>
    </div>
  )
}

function Shop() {
  const { token } = useAuth()
  const handleExpiry = useSessionExpiryHandler()
  const [response, setResponse] = useState<WishlistSourcingResponse | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const search = useCallback(
    async (input: { source: ImportSource; text?: string; url?: string }) => {
      if (!token) return
      setBusy(true)
      setError(null)
      try {
        setResponse(await api.sourceFromWishlist(token, { ...input, limit: 5 }))
      } catch (caught) {
        handleExpiry(caught)
        setError(caught instanceof ApiError ? caught.message : 'Something went wrong')
        setResponse(null)
      } finally {
        setBusy(false)
      }
    },
    [token, handleExpiry],
  )

  const skipped = response?.imported.skipped ?? []

  return (
    <div className="mx-auto max-w-3xl px-5 py-6">
      <ImportPanel onSubmit={search} busy={busy} />

      {error && (
        <p
          data-testid="error"
          className="mt-4 rounded-lg bg-red-50 px-3 py-2 text-xs text-red-700"
        >
          {error}
        </p>
      )}

      {skipped.length > 0 && (
        <div
          data-testid="skipped"
          className="mt-4 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900"
        >
          <p className="font-medium">
            {skipped.length} {skipped.length === 1 ? 'line' : 'lines'} could not be read as a product
          </p>
          <ul className="mt-1 space-y-0.5 font-mono text-[11px] text-amber-800">
            {skipped.map((line) => (
              <li key={line} className="truncate">
                {line}
              </li>
            ))}
          </ul>
          <p className="mt-1">
            Links without a product name in them (Mercari, for example) need the item typed
            alongside.
          </p>
        </div>
      )}

      <div className="mt-6">
        {busy && <ResultsSkeleton />}
        {!busy && response && (
          <>
            <SavingsSummary response={response} />
            <ConnectorNotice
              errors={sharedConnectorErrors(response.sourcing.items)}
              testId="connector-errors"
            />
            {response.sourcing.items.map((item) => (
              <ItemResults
                key={item.item.id}
                result={item}
                reportedElsewhere={sharedConnectorErrors(response.sourcing.items)}
              />
            ))}
          </>
        )}
        {!busy && !response && !error && (
          <p className="py-10 text-center text-xs text-ink-faint">
            Add what you are looking for above. Every result shows its all-in cost and why it
            ranked where it did.
          </p>
        )}
      </div>
    </div>
  )
}

type Mode = 'buy' | 'sell'

function Screen() {
  const { user, loading } = useAuth()
  const [mode, setMode] = useState<Mode>('buy')

  // A seller-only account has nothing to see on the buy side, so it opens on
  // the desk rather than on an import form it cannot use.
  const canBuy = user?.roles.includes('buyer') ?? false
  const effectiveMode: Mode = canBuy ? mode : 'sell'

  if (loading) {
    return (
      <p className="py-16 text-center text-xs text-ink-faint" data-testid="booting">
        Loading…
      </p>
    )
  }

  return (
    <div className="min-h-screen">
      <Header mode={effectiveMode} onModeChange={setMode} />
      {!user ? (
        <div className="px-5 py-10">
          <AuthPanel />
        </div>
      ) : effectiveMode === 'sell' ? (
        <SellerDesk />
      ) : (
        <Shop />
      )}
    </div>
  )
}

export default function App() {
  return (
    <AuthProvider>
      <Screen />
    </AuthProvider>
  )
}
