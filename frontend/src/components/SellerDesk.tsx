/** The seller side: open requests to bid on, and the bids already placed. */
import { useCallback, useEffect, useState } from 'react'

import { ApiError, api } from '../api/client'
import { useAuth, useSessionExpiryHandler } from '../auth/AuthContext'
import { formatCondition, formatMoney } from '../format'
import type { OfferDraft, OfferStatus, RequestView, SellerBid } from '../types'
import { BidForm } from './BidForm'

const STATUS_STYLES: Record<OfferStatus, string> = {
  pending: 'bg-sage-50 text-sage-700 ring-sage-100',
  accepted: 'bg-emerald-50 text-emerald-700 ring-emerald-100',
  declined: 'bg-red-50 text-red-700 ring-red-100',
  withdrawn: 'bg-[#f4f3f0] text-ink-soft ring-black/[0.06]',
  expired: 'bg-[#f4f3f0] text-ink-faint ring-black/[0.06]',
}

function StatusBadge({ status }: { status: OfferStatus }) {
  return (
    <span
      data-testid="bid-status"
      className={`rounded px-1.5 py-0.5 text-[11px] font-medium ring-1 ${STATUS_STYLES[status]}`}
    >
      {status}
    </span>
  )
}

function Chip({ label, value }: { label: string; value: string }) {
  return (
    <span className="rounded-full bg-white px-2 py-0.5 text-[11px] text-ink-soft ring-1 ring-black/[0.06]">
      <span className="text-ink-faint">{label} </span>
      {value}
    </span>
  )
}

function RequestCard({
  request,
  onBid,
  busy,
}: {
  request: RequestView
  onBid: (requestId: string, draft: OfferDraft) => Promise<void>
  busy: boolean
}) {
  const [open, setOpen] = useState(false)
  const { item } = request

  return (
    <article
      data-testid="request-card"
      data-request-id={request.id}
      className="rounded-xl border border-black/[0.07] bg-white p-4 shadow-[0_1px_2px_rgba(0,0,0,0.04)]"
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h4 className="truncate text-sm font-medium text-ink">{item.title}</h4>
          <div className="mt-1.5 flex flex-wrap gap-1.5">
            {item.brand && <Chip label="brand" value={item.brand} />}
            {item.size && <Chip label="size" value={item.size} />}
            {item.color && <Chip label="color" value={item.color} />}
            {item.max_price && <Chip label="budget" value={formatMoney(item.max_price)} />}
          </div>
        </div>
        <div className="shrink-0 text-right">
          <div
            data-testid="offer-count"
            className="text-xs tabular-nums text-ink-soft"
          >
            {request.offer_count} {request.offer_count === 1 ? 'bid' : 'bids'}
          </div>
        </div>
      </div>

      {request.my_offer ? (
        <div
          data-testid="already-bid"
          className="mt-3 flex items-center gap-2 rounded-lg bg-sage-50 px-3 py-2 text-xs text-sage-700"
        >
          <StatusBadge status={request.my_offer.status} />
          <span>
            You bid {formatMoney(request.my_offer.price)} +{' '}
            {formatMoney(request.my_offer.shipping)} shipping ·{' '}
            {formatCondition(request.my_offer.condition)}
          </span>
        </div>
      ) : open ? (
        <BidForm
          item={item}
          busy={busy}
          onCancel={() => setOpen(false)}
          onSubmit={async (draft) => {
            await onBid(request.id, draft)
            setOpen(false)
          }}
        />
      ) : (
        <button
          type="button"
          data-testid="open-bid"
          onClick={() => setOpen(true)}
          className="mt-3 rounded-lg border border-black/10 px-3 py-1.5 text-xs font-medium text-ink hover:border-sage-500"
        >
          Place a bid
        </button>
      )}
    </article>
  )
}

function BidRow({
  bid,
  onWithdraw,
  busy,
}: {
  bid: SellerBid
  onWithdraw: (offerId: string) => void
  busy: boolean
}) {
  const { offer, request } = bid
  const landed = offer.price.amount_cents + offer.shipping.amount_cents

  return (
    <article
      data-testid="bid-row"
      className="rounded-xl border border-black/[0.07] bg-white p-4 shadow-[0_1px_2px_rgba(0,0,0,0.04)]"
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="mb-1 flex items-center gap-1.5">
            <StatusBadge status={offer.status} />
            <span className="text-[11px] text-ink-faint">
              for “{request.item.title}”
            </span>
          </div>
          <h4 className="truncate text-sm font-medium text-ink">{offer.title}</h4>
          {offer.message && (
            <p className="mt-1 text-xs italic text-ink-faint">“{offer.message}”</p>
          )}
        </div>
        <div className="shrink-0 text-right">
          <div className="text-sm font-semibold tabular-nums text-ink">
            {formatMoney({ amount_cents: landed, currency: offer.price.currency })}
          </div>
          <div className="text-[11px] text-ink-faint">
            {formatMoney(offer.price)} + {formatMoney(offer.shipping)} ship
          </div>
        </div>
      </div>

      {offer.status === 'pending' && (
        <button
          type="button"
          data-testid="withdraw"
          disabled={busy}
          onClick={() => onWithdraw(offer.id)}
          className="mt-3 rounded-lg border border-black/10 px-3 py-1.5 text-xs text-ink-soft hover:border-red-300 hover:text-red-700 disabled:opacity-40"
        >
          Withdraw bid
        </button>
      )}
      {offer.status === 'accepted' && (
        <p className="mt-3 text-xs text-emerald-700">
          The buyer accepted this bid. Arrange delivery with them next.
        </p>
      )}
    </article>
  )
}

export function SellerDesk() {
  const { token } = useAuth()
  const handleExpiry = useSessionExpiryHandler()
  const [tab, setTab] = useState<'feed' | 'bids'>('feed')
  const [requests, setRequests] = useState<RequestView[]>([])
  const [bids, setBids] = useState<SellerBid[]>([])
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const refresh = useCallback(async () => {
    if (!token) return
    setLoading(true)
    setError(null)
    try {
      const [feed, mine] = await Promise.all([api.requests(token), api.myOffers(token)])
      setRequests(feed)
      setBids(mine)
    } catch (caught) {
      handleExpiry(caught)
      setError(caught instanceof ApiError ? caught.message : 'Could not load the desk')
    } finally {
      setLoading(false)
    }
  }, [token, handleExpiry])

  useEffect(() => {
    void refresh()
  }, [refresh])

  const placeBid = useCallback(
    async (requestId: string, draft: OfferDraft) => {
      if (!token) return
      setBusy(true)
      setError(null)
      try {
        await api.placeOffer(token, requestId, draft)
        await refresh()
      } catch (caught) {
        handleExpiry(caught)
        setError(caught instanceof ApiError ? caught.message : 'Could not place the bid')
      } finally {
        setBusy(false)
      }
    },
    [token, refresh, handleExpiry],
  )

  const withdraw = useCallback(
    async (offerId: string) => {
      if (!token) return
      setBusy(true)
      setError(null)
      try {
        await api.withdrawOffer(token, offerId)
        await refresh()
      } catch (caught) {
        handleExpiry(caught)
        setError(caught instanceof ApiError ? caught.message : 'Could not withdraw the bid')
      } finally {
        setBusy(false)
      }
    },
    [token, refresh, handleExpiry],
  )

  // A dual-role user's own requests come back in the feed, but bidding on them
  // is rejected server-side — so they are filtered out rather than offered as a
  // dead end. The backend flags them; buyer ids are never sent to sellers.
  const biddable = requests.filter((request) => !request.fulfilled && !request.is_mine)
  const livePending = bids.filter((bid) => bid.offer.status === 'pending').length

  return (
    <div className="mx-auto max-w-3xl px-5 py-6">
      <div className="mb-4 flex gap-1 rounded-lg bg-[#f4f3f0] p-1">
        <button
          type="button"
          data-testid="tab-feed"
          onClick={() => setTab('feed')}
          className={`flex-1 rounded-md px-3 py-1.5 text-xs font-medium transition ${
            tab === 'feed' ? 'bg-white text-ink shadow-sm' : 'text-ink-soft hover:text-ink'
          }`}
        >
          Open requests ({biddable.length})
        </button>
        <button
          type="button"
          data-testid="tab-bids"
          onClick={() => setTab('bids')}
          className={`flex-1 rounded-md px-3 py-1.5 text-xs font-medium transition ${
            tab === 'bids' ? 'bg-white text-ink shadow-sm' : 'text-ink-soft hover:text-ink'
          }`}
        >
          My bids ({livePending} live)
        </button>
      </div>

      {error && (
        <p
          data-testid="seller-error"
          className="mb-4 rounded-lg bg-red-50 px-3 py-2 text-xs text-red-700"
        >
          {error}
        </p>
      )}

      {loading ? (
        <div data-testid="seller-loading" className="grid gap-2.5">
          {[0, 1].map((index) => (
            <div
              key={index}
              className="h-24 animate-pulse rounded-xl border border-black/[0.05] bg-white/60"
            />
          ))}
        </div>
      ) : tab === 'feed' ? (
        biddable.length === 0 ? (
          <p data-testid="no-requests" className="py-10 text-center text-xs text-ink-faint">
            No open requests right now. When a buyer posts what they are looking for, it
            appears here.
          </p>
        ) : (
          <div className="grid gap-2.5">
            {biddable.map((request) => (
              <RequestCard
                key={request.id}
                request={request}
                onBid={placeBid}
                busy={busy}
              />
            ))}
          </div>
        )
      ) : bids.length === 0 ? (
        <p data-testid="no-bids" className="py-10 text-center text-xs text-ink-faint">
          You have not bid on anything yet.
        </p>
      ) : (
        <div className="grid gap-2.5">
          {bids.map((bid) => (
            <BidRow key={bid.offer.id} bid={bid} onWithdraw={withdraw} busy={busy} />
          ))}
        </div>
      )}
    </div>
  )
}
