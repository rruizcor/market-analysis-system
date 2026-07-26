/** Everything found for one wishlist item, including what went wrong. */
import { formatConnector, formatMoney } from '../format'
import type { ItemSourcingResult } from '../types'
import { ConnectorNotice } from './ConnectorNotice'
import { ResultCard } from './ResultCard'

function Chip({ label, value }: { label: string; value: string }) {
  return (
    <span className="rounded-full bg-white px-2 py-0.5 text-[11px] text-ink-soft ring-1 ring-black/[0.06]">
      <span className="text-ink-faint">{label} </span>
      {value}
    </span>
  )
}

export function ItemResults({
  result,
  reportedElsewhere = {},
}: {
  result: ItemSourcingResult
  /** Errors already shown once at the top, so they are not repeated here. */
  reportedElsewhere?: Record<string, string>
}) {
  const { item } = result
  const unique = Object.fromEntries(
    Object.entries(result.connector_errors).filter(
      ([connector, reason]) => reportedElsewhere[connector] !== reason,
    ),
  )

  return (
    <section data-testid="item-results" className="mb-8">
      <header className="mb-3">
        <h3 className="text-base font-medium text-ink">{item.title}</h3>
        <div className="mt-1.5 flex flex-wrap gap-1.5">
          {item.brand && <Chip label="brand" value={item.brand} />}
          {item.size && <Chip label="size" value={item.size} />}
          {item.color && <Chip label="color" value={item.color} />}
          {item.category && <Chip label="type" value={item.category} />}
          {item.max_price && <Chip label="under" value={formatMoney(item.max_price)} />}
          {item.reference_price && (
            <Chip label="listed at" value={formatMoney(item.reference_price)} />
          )}
        </div>
      </header>

      {/* Partial failure is reported, never swallowed. */}
      <ConnectorNotice errors={unique} testId="item-connector-errors" />

      {result.results.length === 0 ? (
        <div
          data-testid="no-results"
          className="rounded-xl border border-dashed border-black/10 bg-white/50 px-4 py-6 text-center"
        >
          <p className="text-sm text-ink-soft">No matches within these constraints.</p>
          <p className="mt-1 text-xs text-ink-faint">
            Searched {result.listings_considered}{' '}
            {result.listings_considered === 1 ? 'listing' : 'listings'} across{' '}
            {result.connectors_queried.map(formatConnector).join(', ') || 'no sources'}.
            {item.max_price && ' Try raising the budget or relaxing the size.'}
          </p>
        </div>
      ) : (
        <>
          <div className="grid gap-2.5">
            {result.results.map((entry, index) => (
              <ResultCard key={entry.listing.connector + entry.listing.external_id} entry={entry} rank={index + 1} />
            ))}
          </div>
          <p className="mt-2 text-[11px] text-ink-faint">
            {result.results.length} of {result.listings_considered} listings matched, from{' '}
            {result.connectors_queried.map(formatConnector).join(', ')}.
          </p>
        </>
      )}
    </section>
  )
}
