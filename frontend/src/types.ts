/** Mirrors the backend's Pydantic models. Keep in sync with src/models/. */

export interface Money {
  amount_cents: number
  currency: string
}

export type Condition =
  | 'new_with_tags'
  | 'new_without_tags'
  | 'excellent'
  | 'good'
  | 'fair'
  | 'poor'
  | 'unknown'

export interface SellerRef {
  id: string
  display_name: string
  platform: string
  rating: number | null
  sales_count: number | null
  verified: boolean
}

export interface Listing {
  connector: string
  external_id: string
  title: string
  url: string
  price: Money
  shipping: Money
  estimated_tax: Money
  brand: string | null
  size: string | null
  color: string | null
  category: string | null
  condition: Condition
  seller: SellerRef | null
  image_url: string | null
  available: boolean
}

export interface CanonicalItem {
  id: string
  title: string
  keywords: string[]
  brand: string | null
  category: string | null
  size: string | null
  color: string | null
  condition_floor: Condition
  max_price: Money | null
  reference_price: Money | null
  quantity: number
  source: string
  source_url: string | null
}

export interface RankedListing {
  listing: Listing
  match_score: number
  price_score: number
  seller_score: number
  rank_score: number
  landed_cost: Money
  savings_vs_reference: Money | null
  reasons: string[]
}

export interface ItemSourcingResult {
  item: CanonicalItem
  results: RankedListing[]
  connectors_queried: string[]
  /** Connector name -> why it failed. Partial failure, not total. */
  connector_errors: Record<string, string>
  listings_considered: number
}

export interface SourcingResponse {
  items: ItemSourcingResult[]
  generated_at: string
}

export type OfferStatus = 'pending' | 'accepted' | 'declined' | 'withdrawn' | 'expired'

export interface SellerOffer {
  id: string
  request_id: string
  seller: SellerRef
  title: string
  price: Money
  shipping: Money
  condition: Condition
  brand: string | null
  size: string | null
  color: string | null
  url: string | null
  image_url: string | null
  message: string | null
  status: OfferStatus
  created_at: string
  expires_at: string
}

/** A buyer request as a seller sees it — the buyer's identity is not included. */
export interface RequestView {
  id: string
  item: CanonicalItem
  created_at: string
  expires_at: string
  fulfilled: boolean
  /** True when the caller posted this request — they cannot bid on it. */
  is_mine: boolean
  offer_count: number
  my_offer: SellerOffer | null
}

export interface SellerBid {
  offer: SellerOffer
  request: RequestView
}

export interface BuyerRequestWithOffers {
  request: RequestView
  offers: SellerOffer[]
}

export interface OfferDraft {
  title: string
  price: Money
  shipping: Money
  condition: Condition
  brand?: string | null
  size?: string | null
  color?: string | null
  url?: string | null
  message?: string | null
}

export interface WishlistImportResult {
  source: string
  items: CanonicalItem[]
  /** Lines that could not be parsed into a product. */
  skipped: string[]
}

export interface WishlistSourcingResponse {
  imported: WishlistImportResult
  sourcing: SourcingResponse
}

export type UserRole = 'buyer' | 'seller'

export interface User {
  id: string
  email: string
  display_name: string
  roles: UserRole[]
  created_at: string
  disabled: boolean
}

export interface TokenResponse {
  access_token: string
  token_type: string
  user: User
}

export interface ConnectorInfo {
  name: string
  display_name: string
  requires_credentials: boolean
  configured: boolean
}

export type ImportSource = 'manual' | 'csv' | 'amazon_public'
