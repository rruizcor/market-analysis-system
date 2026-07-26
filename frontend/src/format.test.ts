import { describe, expect, it } from 'vitest'

import { sharedConnectorErrors } from './components/ConnectorNotice'
import { describeSeller, formatConnector, formatMoney, formatScore } from './format'

describe('formatMoney', () => {
  it('renders minor units as currency', () => {
    expect(formatMoney({ amount_cents: 3997, currency: 'USD' })).toBe('$39.97')
  })

  it('keeps exact cents', () => {
    expect(formatMoney({ amount_cents: 5, currency: 'USD' })).toBe('$0.05')
  })

  it('handles a missing amount', () => {
    expect(formatMoney(null)).toBe('—')
  })
})

describe('describeSeller', () => {
  it('reports an unrated seller as new, not as bad', () => {
    expect(describeSeller(null, null)).toBe('New seller')
  })

  it('combines rating and volume', () => {
    expect(describeSeller(4.9, 400)).toBe('4.9★ · 400 sales')
  })

  it('copes with a rating but no sales count', () => {
    expect(describeSeller(4.5, null)).toBe('4.5★')
  })
})

describe('formatScore', () => {
  it('renders a 0..1 score as a percentage', () => {
    expect(formatScore(0.858)).toBe('86%')
  })
})

describe('formatConnector', () => {
  it('labels a direct seller offer', () => {
    expect(formatConnector('seller_offers')).toBe('Direct offer')
  })

  it('falls back to the raw name for an unknown connector', () => {
    expect(formatConnector('newmarket')).toBe('newmarket')
  })
})

describe('sharedConnectorErrors', () => {
  const item = (errors: Record<string, string>) =>
    ({ connector_errors: errors }) as never

  it('hoists an error common to every item', () => {
    const shared = sharedConnectorErrors([item({ poshmark: 'down' }), item({ poshmark: 'down' })])
    expect(shared).toEqual({ poshmark: 'down' })
  })

  it('leaves an error affecting only one item in place', () => {
    const shared = sharedConnectorErrors([item({ ebay: 'timeout' }), item({})])
    expect(shared).toEqual({})
  })

  it('does not hoist the same connector failing for different reasons', () => {
    const shared = sharedConnectorErrors([item({ ebay: 'timeout' }), item({ ebay: '500' })])
    expect(shared).toEqual({})
  })

  it('handles an empty response', () => {
    expect(sharedConnectorErrors([])).toEqual({})
  })
})
