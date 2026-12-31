import { describe, expect, it } from 'vitest'

import { compareWithIndices, formatMarketPrice, type MarketItem } from '@/lib/market-watch'
import type { HoldingLike } from '@/lib/stock-market'

function holding(over: Partial<HoldingLike>): HoldingLike {
  return {
    name: 'x', ticker: 'X', type: 'stock', wallet_name: null, currency: 'BRL', invested: null,
    value: '100.00', invested_primary: null, value_primary: '100.00', payouts: null, payouts_primary: null,
    day_change: '0.00', ...over,
  }
}

function index(key: string, day: string | null): MarketItem {
  return {
    key, kind: 'index', symbol: key, currency: null, price: '1', day_change_pct: day, ytd_pct: null,
    price_date: null, quoted_at: null,
  }
}

describe('compareWithIndices', () => {
  const items = [index('ibovespa', '0.50'), index('ifix', '-0.20'), index('sp500', '1.00')]

  it('measures each part against what it was worth at the previous close', () => {
    expect(compareWithIndices([
      holding({ day_change: '10.00', value: '110.00' }),
      holding({ type: 'etf', day_change: '-5.00', value: '95.00' }),
      holding({ type: 'reit', day_change: '-2.00', value: '98.00' }),
      // In dollars, so the rate's move is not in it.
      holding({ currency: 'USD', type: 'etf', day_change: '3.00', value: '103.00', value_primary: '500.00' }),
    ], items)).toEqual([
      { key: 'stocks', index: 'ibovespa', mine: 2.5, theirs: 0.5 },
      { key: 'reits', index: 'ifix', mine: -2, theirs: -0.2 },
      { key: 'us', index: 'sp500', mine: 3, theirs: 1 },
    ])
  })

  it('leaves out a part with nothing held, a BDR, a coin and an index with no quote', () => {
    expect(compareWithIndices([
      holding({ type: 'bdr', day_change: '1.00' }),
      holding({ type: 'reit', day_change: null }),
      holding({ currency: 'EUR', day_change: '1.00' }),
      holding({ type: 'reit', outside_session: true }),
      holding({ day_change: '1.00', value: '101.00' }),
    ], [index('ibovespa', null), index('ifix', '0.10')])).toEqual([])
  })
})

describe('an index with no trading in the latest session', () => {
  it('is compared with nothing', () => {
    const items = [{ ...index('ibovespa', '0.00'), outside_session: true }, index('sp500', '1.00')]
    expect(compareWithIndices([
      holding({ day_change: '10.00', value: '110.00' }),
      holding({ currency: 'USD', day_change: '3.00', value: '103.00' }),
    ], items).map((part) => part.key)).toEqual(['us'])
  })
})

describe('formatMarketPrice', () => {
  it('reads an index in points, a rate to four places and bitcoin in dollars', () => {
    expect(formatMarketPrice({ kind: 'index', currency: null, key: 'ibovespa' }, 165999.55, 'pt-BR')).toBe('165.999,55')
    expect(formatMarketPrice({ kind: 'currency', currency: 'BRL', key: 'usd' }, 5.6795, 'pt-BR')).toMatch(/^R\$\s5,6795$/)
    expect(formatMarketPrice({ kind: 'currency', currency: 'USD', key: 'btc' }, 46111.33, 'en-US')).toBe('$46,111.33')
  })
})
