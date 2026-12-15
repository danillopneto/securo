import { describe, expect, it } from 'vitest'

import {
  changeSincePurchase, displayTicker, nextStockSort, oldestQuote, sortStocks, stockTotals,
  type StockPosition,
} from '@/lib/stock-market'
import type { AssetTransaction } from '@/types'

function position(id: string, over: Partial<StockPosition> = {}): StockPosition {
  return {
    asset_id: id, name: id, ticker: id, type: 'stock', logo_url: null, group_id: null,
    wallet_name: null, currency: 'BRL', units: '10', average_price: '10', price: '12',
    day_change_pct: '1.00', price_date: null, quoted_at: '2026-12-15T19:30:00Z',
    is_saved_price: false, invested: '100.00', value: '120.00', profit: '20.00',
    profit_pct: '20.00', invested_primary: '100.00', value_primary: '120.00', value_usd: '24.00',
    ...over,
  }
}

function tx(over: Partial<AssetTransaction>): AssetTransaction {
  return {
    id: 't', asset_id: 'a', kind: 'buy', quantity: 1, price: 100, fee: 0, date: '2026-01-10',
    source: 'manual', notes: null, old_units: null, new_units: null, asset_name: null,
    ticker: null, currency: 'BRL', logo_url: null, ...over,
  }
}

describe('stockTotals', () => {
  it('adds up the primary currency and takes the percentage of the cost', () => {
    const totals = stockTotals([
      position('a'),
      position('b', { invested_primary: '300.00', value_primary: '180.00', value_usd: '36.00' }),
    ])
    expect(totals).toEqual({
      invested: 400, value: 300, valueUsd: 60, profit: -100, profitPct: -25, partial: false,
    })
  })

  it('leaves a holding without a cost out of the profit and says so', () => {
    const totals = stockTotals([
      position('a'), position('free', { invested_primary: null, value_primary: '50.00' }),
    ])
    expect(totals).toMatchObject({ value: 170, profit: 20, profitPct: 20, partial: true })
  })

  it('has no percentage with nothing invested', () => {
    expect(stockTotals([]).profitPct).toBeNull()
  })
})

describe('sortStocks', () => {
  const ids = (rows: StockPosition[]) => rows.map((row) => row.asset_id)

  it('keeps rows with no change at the bottom in both directions', () => {
    const rows = [
      position('none', { day_change_pct: null }),
      position('down', { day_change_pct: '-2.00' }),
      position('up', { day_change_pct: '3.00' }),
    ]
    expect(ids(sortStocks(rows, { key: 'dayChange', direction: 'desc' }, 'pt-BR'))).toEqual(['up', 'down', 'none'])
    expect(ids(sortStocks(rows, { key: 'dayChange', direction: 'asc' }, 'pt-BR'))).toEqual(['down', 'up', 'none'])
  })

  it('compares prices in different currencies once converted', () => {
    const rows = [
      position('brl', { price: '50' }),
      position('usd', { currency: 'USD', price: '20', value: '200.00', value_primary: '1000.00' }),
    ]
    expect(ids(sortStocks(rows, { key: 'price', direction: 'desc' }, 'pt-BR'))).toEqual(['usd', 'brl'])
  })

  it('cycles back to the original order', () => {
    const first = nextStockSort(null, 'value')
    const second = nextStockSort(first, 'value')
    expect([first?.direction, second?.direction, nextStockSort(second, 'value')]).toEqual(['desc', 'asc', null])
    expect(nextStockSort(null, 'asset')?.direction).toBe('asc')
  })
})

describe('changeSincePurchase', () => {
  it('compares the price paid with the price now', () => {
    expect(changeSincePurchase(tx({ price: 50 }), [], 48)).toBeCloseTo(-4)
  })

  it('brings a price paid before a split to the units after it', () => {
    const before = tx({ price: 100 })
    const sameDay = tx({ price: 10, date: '2026-06-01' })
    const ledger = [before, sameDay, tx({ kind: 'split', date: '2026-06-01', old_units: 1, new_units: 10 })]
    expect(changeSincePurchase(before, ledger, 12)).toBeCloseTo(20)
    expect(changeSincePurchase(sameDay, ledger, 12)).toBeCloseTo(20)
  })

  it('has nothing to say about a sale, a free share or a missing price', () => {
    expect(changeSincePurchase(tx({ kind: 'sell' }), [], 10)).toBeNull()
    expect(changeSincePurchase(tx({ price: 0 }), [], 10)).toBeNull()
    expect(changeSincePurchase(tx({}), [], null)).toBeNull()
  })
})

it('reads the oldest live quote, not a saved price', () => {
  expect(oldestQuote([
    position('a', { quoted_at: '2026-12-15T19:30:00Z' }),
    position('b', { quoted_at: '2026-12-15T19:20:00Z' }),
    position('saved', { quoted_at: '2026-12-01T10:00:00Z', is_saved_price: true }),
  ])).toBe('2026-12-15T19:20:00Z')
  expect(oldestQuote([])).toBeNull()
})

it('drops only the B3 suffix from a ticker', () => {
  expect(['SUZB3.SA', 'AAPL', 'VOD.L'].map(displayTicker)).toEqual(['SUZB3', 'AAPL', 'VOD.L'])
})
