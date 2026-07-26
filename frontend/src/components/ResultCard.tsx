/** One ranked buy option, with the reasoning it was ranked on. */
import {
  describeSeller,
  formatCondition,
  formatConnector,
  formatMoney,
  formatScore,
} from '../format'
import type { RankedListing } from '../types'

function ScoreBar({ label, value }: { label: string; value: number }) {
  return (
    <div className="flex items-center gap-2">
      <span className="w-16 shrink-0 text-xs text-ink-faint">{label}</span>
      <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-sage-100">
        <div
          className="h-full rounded-full bg-sage-500"
          style={{ width: `${Math.round(value * 100)}%` }}
        />
      </div>
      <span className="w-9 shrink-0 text-right text-xs tabular-nums text-ink-soft">
        {formatScore(value)}
      </span>
    </div>
  )
}

export function ResultCard({
  entry,
  rank,
}: {
  entry: RankedListing
  rank: number
}) {
  const { listing } = entry
  const isDirectOffer = listing.connector === 'seller_offers'
  const savings = entry.savings_vs_reference

  return (
    <article
      data-testid="result-card"
      className="rounded-xl border border-black/[0.07] bg-white p-4 shadow-[0_1px_2px_rgba(0,0,0,0.04)]"
    >
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <div className="mb-1 flex flex-wrap items-center gap-1.5">
            <span className="rounded bg-ink px-1.5 py-0.5 text-[11px] font-medium text-white">
              #{rank}
            </span>
            <span
              className={`rounded px-1.5 py-0.5 text-[11px] font-medium ${
                isDirectOffer
                  ? 'bg-sage-500 text-white'
                  : 'bg-sage-50 text-sage-700 ring-1 ring-sage-100'
              }`}
            >
              {formatConnector(listing.connector)}
            </span>
            <span className="text-[11px] text-ink-faint">
              {formatCondition(listing.condition)}
            </span>
          </div>

          <h4 className="truncate text-sm font-medium text-ink" title={listing.title}>
            {listing.title}
          </h4>

          <p className="mt-1 text-xs text-ink-faint">
            {listing.seller
              ? `${listing.seller.display_name} · ${describeSeller(
                  listing.seller.rating,
                  listing.seller.sales_count,
                )}`
              : 'Seller unknown'}
          </p>
        </div>

        <div className="shrink-0 text-right">
          <div
            data-testid="landed-cost"
            className="text-lg font-semibold tabular-nums text-ink"
          >
            {formatMoney(entry.landed_cost)}
          </div>
          <div className="text-[11px] text-ink-faint">
            {formatMoney(listing.price)} + {formatMoney(listing.shipping)} ship
          </div>
          {savings && savings.amount_cents > 0 && (
            <div
              data-testid="savings"
              className="mt-1 inline-block rounded bg-sage-50 px-1.5 py-0.5 text-[11px] font-medium text-sage-700"
            >
              saves {formatMoney(savings)}
            </div>
          )}
        </div>
      </div>

      {/* The score breakdown is shown, not hidden: a ranking the buyer cannot
          interrogate is a ranking they cannot trust. */}
      <div className="mt-3 grid gap-1.5 border-t border-black/5 pt-3">
        <ScoreBar label="Match" value={entry.match_score} />
        <ScoreBar label="Price" value={entry.price_score} />
        <ScoreBar label="Seller" value={entry.seller_score} />
      </div>

      {entry.reasons.length > 0 && (
        <ul data-testid="reasons" className="mt-3 flex flex-wrap gap-1.5">
          {entry.reasons.map((reason) => (
            <li
              key={reason}
              className="rounded bg-[#f4f3f0] px-1.5 py-0.5 text-[11px] text-ink-soft"
            >
              {reason}
            </li>
          ))}
        </ul>
      )}

      <a
        href={listing.url}
        target="_blank"
        rel="noreferrer noopener"
        className="mt-3 inline-block text-xs font-medium text-sage-600 underline-offset-2 hover:underline"
      >
        {isDirectOffer ? 'Review this offer' : 'View listing'} →
      </a>
    </article>
  )
}
