/** Thin typed wrapper over the Rewear API. */
import type {
  ConnectorInfo,
  ImportSource,
  OfferDraft,
  RequestView,
  SellerBid,
  SellerOffer,
  TokenResponse,
  User,
  WishlistSourcingResponse,
} from '../types'

/** An API call that failed, carrying the server's own explanation. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message)
    this.name = 'ApiError'
  }

  /** True when the session is gone and the user must sign in again. */
  get isUnauthorized(): boolean {
    return this.status === 401
  }
}

/** Pull the server's `detail` out of an error body, whatever shape it took. */
async function readError(response: Response): Promise<string> {
  try {
    const body = await response.json()
    const detail = body?.detail
    if (typeof detail === 'string') return detail
    if (Array.isArray(detail) && detail.length > 0) {
      // FastAPI validation errors arrive as a list of {loc, msg}.
      return detail.map((entry) => entry?.msg ?? String(entry)).join('; ')
    }
    return response.statusText || 'request failed'
  } catch {
    return response.statusText || 'request failed'
  }
}

async function request<T>(
  path: string,
  options: { method?: string; body?: unknown; token?: string | null } = {},
): Promise<T> {
  const headers: Record<string, string> = {}
  if (options.body !== undefined) headers['content-type'] = 'application/json'
  if (options.token) headers['authorization'] = `Bearer ${options.token}`

  let response: Response
  try {
    response = await fetch(path, {
      method: options.method ?? 'GET',
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
    })
  } catch {
    // A network failure is not an HTTP status; surface it as one anyway so
    // callers have a single error type to handle.
    throw new ApiError(0, 'could not reach the server — is the API running?')
  }

  if (!response.ok) throw new ApiError(response.status, await readError(response))
  return (await response.json()) as T
}

export const api = {
  register: (input: {
    email: string
    password: string
    display_name: string
    roles: string[]
  }) => request<TokenResponse>('/api/auth/register', { method: 'POST', body: input }),

  login: (input: { email: string; password: string }) =>
    request<TokenResponse>('/api/auth/login', { method: 'POST', body: input }),

  me: (token: string) => request<User>('/api/auth/me', { token }),

  connectors: () => request<ConnectorInfo[]>('/api/connectors'),

  /** Open requests: the seller feed, or a buyer's own requests. */
  requests: (token: string) => request<RequestView[]>('/api/requests', { token }),

  /** Every bid the caller has placed, in any state. */
  myOffers: (token: string) => request<SellerBid[]>('/api/offers/mine', { token }),

  placeOffer: (token: string, requestId: string, draft: OfferDraft) =>
    request<SellerOffer>(`/api/requests/${requestId}/offers`, {
      method: 'POST',
      token,
      body: draft,
    }),

  withdrawOffer: (token: string, offerId: string) =>
    request<SellerOffer>(`/api/offers/${offerId}/withdraw`, { method: 'POST', token }),

  sourceFromWishlist: (
    token: string,
    input: { source: ImportSource; text?: string; url?: string; limit?: number },
  ) =>
    request<WishlistSourcingResponse>('/api/sourcing/from-wishlist', {
      method: 'POST',
      token,
      body: input,
    }),
}
