/** Display helpers. Pure functions, so they are unit tested directly. */
import type { Condition, Money } from './types'

/** Render minor units as currency. The backend never sends floats. */
export function formatMoney(money: Money | null | undefined): string {
  if (!money) return '—'
  return new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency: money.currency || 'USD',
  }).format(money.amount_cents / 100)
}

const CONDITION_LABELS: Record<Condition, string> = {
  new_with_tags: 'New with tags',
  new_without_tags: 'New without tags',
  excellent: 'Excellent',
  good: 'Good',
  fair: 'Fair',
  poor: 'Poor',
  unknown: 'Condition unstated',
}

export function formatCondition(condition: Condition): string {
  return CONDITION_LABELS[condition] ?? 'Condition unstated'
}

/** 0..1 -> a percentage string for scores. */
export function formatScore(score: number): string {
  return `${Math.round(score * 100)}%`
}

/**
 * Describe a seller in one line.
 *
 * An unrated seller is reported as new rather than as bad — the backend scores
 * them at a neutral 0.5 for the same reason.
 */
export function describeSeller(
  rating: number | null,
  salesCount: number | null,
): string {
  if (rating === null && salesCount === null) return 'New seller'
  const parts: string[] = []
  if (rating !== null) parts.push(`${rating.toFixed(1)}★`)
  if (salesCount !== null) parts.push(`${salesCount.toLocaleString()} sales`)
  return parts.join(' · ')
}

/** Connector name -> a label a shopper would recognize. */
export function formatConnector(name: string): string {
  const labels: Record<string, string> = {
    mock: 'Sample catalog',
    seller_offers: 'Direct offer',
    ebay: 'eBay',
    poshmark: 'Poshmark',
    mercari: 'Mercari',
  }
  return labels[name] ?? name
}
