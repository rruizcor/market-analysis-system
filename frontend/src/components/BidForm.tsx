/** Place a bid on an open buyer request. */
import { useState } from 'react'

import { formatMoney } from '../format'
import type { CanonicalItem, Condition, OfferDraft } from '../types'

const CONDITIONS: { value: Condition; label: string }[] = [
  { value: 'new_with_tags', label: 'New with tags' },
  { value: 'new_without_tags', label: 'New without tags' },
  { value: 'excellent', label: 'Excellent' },
  { value: 'good', label: 'Good' },
  { value: 'fair', label: 'Fair' },
]

/** Dollars typed by a human -> exact minor units. Never a float in transit. */
function toCents(input: string): number | null {
  const cleaned = input.trim().replace(/^\$/, '')
  if (!/^\d+(\.\d{1,2})?$/.test(cleaned)) return null
  return Math.round(Number(cleaned) * 100)
}

export function BidForm({
  item,
  onSubmit,
  onCancel,
  busy,
}: {
  item: CanonicalItem
  onSubmit: (draft: OfferDraft) => void
  onCancel: () => void
  busy: boolean
}) {
  // Pre-fill from what the buyer asked for; the seller edits to match the
  // actual garment they hold.
  const [title, setTitle] = useState(item.title)
  const [price, setPrice] = useState('')
  const [shipping, setShipping] = useState('0')
  const [condition, setCondition] = useState<Condition>('good')
  const [message, setMessage] = useState('')

  const priceCents = toCents(price)
  const shippingCents = toCents(shipping)
  const valid = title.trim().length > 0 && priceCents !== null && shippingCents !== null
  const landed =
    priceCents !== null && shippingCents !== null ? priceCents + shippingCents : null

  const overBudget =
    landed !== null && item.max_price !== null && landed > item.max_price.amount_cents

  function submit(event: React.FormEvent) {
    event.preventDefault()
    if (!valid || busy || priceCents === null || shippingCents === null) return
    onSubmit({
      title: title.trim(),
      price: { amount_cents: priceCents, currency: 'USD' },
      shipping: { amount_cents: shippingCents, currency: 'USD' },
      condition,
      brand: item.brand,
      size: item.size,
      color: item.color,
      message: message.trim() || null,
    })
  }

  const field =
    'w-full rounded-lg border border-black/10 bg-[#fdfdfc] px-2.5 py-1.5 text-xs text-ink placeholder:text-ink-faint/60 focus:border-sage-500 focus:outline-none focus:ring-1 focus:ring-sage-500'

  return (
    <form
      onSubmit={submit}
      data-testid="bid-form"
      className="mt-3 rounded-lg border border-black/10 bg-[#faf9f7] p-3"
    >
      <label className="mb-1 block text-[11px] font-medium text-ink-soft">
        What you are offering
      </label>
      <input
        data-testid="bid-title"
        value={title}
        onChange={(event) => setTitle(event.target.value)}
        className={field}
      />

      <div className="mt-2 grid grid-cols-3 gap-2">
        <div>
          <label className="mb-1 block text-[11px] text-ink-faint">Price</label>
          <input
            data-testid="bid-price"
            value={price}
            onChange={(event) => setPrice(event.target.value)}
            placeholder="45.00"
            inputMode="decimal"
            className={field}
          />
        </div>
        <div>
          <label className="mb-1 block text-[11px] text-ink-faint">Shipping</label>
          <input
            data-testid="bid-shipping"
            value={shipping}
            onChange={(event) => setShipping(event.target.value)}
            inputMode="decimal"
            className={field}
          />
        </div>
        <div>
          <label className="mb-1 block text-[11px] text-ink-faint">Condition</label>
          <select
            data-testid="bid-condition"
            value={condition}
            onChange={(event) => setCondition(event.target.value as Condition)}
            className={field}
          >
            {CONDITIONS.map((entry) => (
              <option key={entry.value} value={entry.value}>
                {entry.label}
              </option>
            ))}
          </select>
        </div>
      </div>

      <input
        data-testid="bid-message"
        value={message}
        onChange={(event) => setMessage(event.target.value)}
        placeholder="Note to the buyer (optional)"
        className={`${field} mt-2`}
      />

      {landed !== null && (
        <p
          data-testid="bid-landed"
          className={`mt-2 text-[11px] ${overBudget ? 'text-amber-700' : 'text-ink-faint'}`}
        >
          Buyer pays {formatMoney({ amount_cents: landed, currency: 'USD' })} all-in
          {overBudget && item.max_price && (
            <> — over their {formatMoney(item.max_price)} budget, so it will be filtered out</>
          )}
        </p>
      )}

      <div className="mt-3 flex gap-2">
        <button
          type="submit"
          data-testid="bid-submit"
          disabled={!valid || busy}
          className="rounded-lg bg-ink px-3 py-1.5 text-xs font-medium text-white disabled:bg-ink/25"
        >
          {busy ? 'Placing…' : 'Place bid'}
        </button>
        <button
          type="button"
          onClick={onCancel}
          className="rounded-lg px-3 py-1.5 text-xs text-ink-soft hover:bg-black/[0.04]"
        >
          Cancel
        </button>
      </div>
    </form>
  )
}
