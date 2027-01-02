import { describe, expect, it } from 'vitest'

import {
  asToday, changeSincePurchase, currentStockFilter, displayTicker, filterStocks, isClosedToday, nextStockSort,
  NO_STOCK_FILTER, oldestQuote, profitInPrimary, resultTotals, sortStocks, stockTotals, investedInUsd,
  profitInUsd, upsideToCost,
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
    payouts: '0.00', payouts_primary: '0.00',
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

describe('upsideToCost', () => {
  it('is the rise back to the cost, and nothing once there', () => {
    expect(upsideToCost(1800, 1665.95)).toBeCloseTo(8.05, 2)
    expect(upsideToCost(750, 804.8)).toBeNull()
    expect(upsideToCost(100, 100)).toBeNull()
    expect(upsideToCost(null, 100)).toBeNull()
    expect(upsideToCost(100, 0)).toBeNull()
  })
})

describe('amounts in dollars', () => {
  it("uses today's rate, or the holding's own dollars", () => {
    expect([investedInUsd(position('a')), profitInUsd(position('a'))]).toEqual([20, 4])
    const own = position('b', { currency: 'USD', invested: '90.00', value_usd: '80.00', value_primary: null })
    expect([investedInUsd(own), profitInUsd(own)]).toEqual([90, -10])
  })

  it('has none without a rate or a cost', () => {
    expect(investedInUsd(position('a', { value_usd: null }))).toBeNull()
    expect(profitInUsd(position('a', { invested_primary: null }))).toBeNull()
  })
})

describe('stockTotals', () => {
  it('adds up the primary currency and takes the percentage of the cost', () => {
    const totals = stockTotals([
      position('a', { payouts: '10.00', payouts_primary: '10.00' }),
      position('b', { invested_primary: '300.00', value_primary: '180.00', value_usd: '36.00' }),
    ])
    expect(totals).toEqual({
      invested: 400, value: 300, profit: -100, investedUsd: 80, valueUsd: 60, profitUsd: -20,
      payouts: 10, withPayouts: -90, withPayoutsUsd: -18, withPayoutsPct: -22.5,
      profitPct: -25, upside: expect.closeTo(33.33, 2), partial: false,
    })
  })

  it('leaves a holding without a cost out of the profit and says so', () => {
    const totals = stockTotals([
      position('a'), position('free', { invested_primary: null, value_primary: '50.00' }),
    ])
    expect(totals).toMatchObject({ value: 170, profit: 20, profitPct: 20, partial: true })
    // Nor do its payouts count as a gain on a cost nobody knows.
    const free = position('free', { invested_primary: null, payouts_primary: '9.00' })
    expect(stockTotals([position('a'), free])).toMatchObject({ payouts: 9, withPayouts: 20 })
  })

  it('has no percentage with nothing invested', () => {
    expect(stockTotals([]).profitPct).toBeNull()
  })
})

describe('asToday', () => {
  const closed = [{ exchange: 'b3' as const, is_open: false, next_session: '2027-01-04' }]
  const open = [{ exchange: 'b3' as const, is_open: true, next_session: null }]
  const held = position('a', { exchange: 'b3', price_date: '2026-12-30', day_change: '5.00', day_change_primary: '5.00' })
  const still = { day_change_pct: '0.00', day_change: '0.00', day_change_primary: '0.00', outside_session: true }

  it('is still on a closed day and before the first price of an open one', () => {
    expect(asToday(held, closed, '2027-01-01')).toMatchObject(still)
    expect(isClosedToday(held, closed, '2027-01-01')).toBe(true)
    expect(asToday(held, open, '2027-01-04')).toMatchObject(still)
    expect(isClosedToday(held, open, '2027-01-04')).toBe(false)
  })

  it("keeps a price from today, whatever the calendar says, and an unknown exchange's last session", () => {
    expect(asToday(held, closed, '2026-12-30')).toBe(held)
    expect(isClosedToday(held, closed, '2026-12-30')).toBe(false)
    const elsewhere = { ...held, exchange: null }
    expect(asToday(elsewhere, closed, '2027-01-01')).toBe(elsewhere)
  })

  it('shows a holding with no quote as still only when closed', () => {
    const unquoted = position('a', { exchange: 'b3', day_change_pct: null })
    expect(asToday(unquoted, open, '2027-01-04').day_change_pct).toBeNull()
    expect(asToday(unquoted, closed, '2027-01-01').day_change_pct).toBe('0.00')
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

  it('sorts by the profit in percent, not by its amount, with no cost at the bottom', () => {
    const rows = [
      position('unknown', { profit: null, profit_pct: null }),
      position('big', { profit: '900.00', profit_pct: '5.00' }),
      position('small', { profit: '10.00', profit_pct: '80.00' }),
      position('loss', { profit: '-50.00', profit_pct: '-12.00' }),
    ]
    expect(ids(sortStocks(rows, { key: 'profitPct', direction: 'desc' }, 'pt-BR'))).toEqual(['small', 'big', 'loss', 'unknown'])
    expect(ids(sortStocks(rows, { key: 'profitPct', direction: 'asc' }, 'pt-BR'))).toEqual(['loss', 'big', 'small', 'unknown'])
    expect(nextStockSort(null, 'profitPct')?.direction).toBe('desc')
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

describe('filterStocks', () => {
  const itau = position('itau', { name: 'Itaú Unibanco', ticker: 'ITUB4.SA', wallet_name: 'XP' })
  const etf = position('etf', { name: 'Hashdex', ticker: 'HASH11.SA', type: 'etf', wallet_name: 'XP' })
  const reit = position('reit', { name: 'Maxi Renda', ticker: 'MXRF11.SA', type: 'reit' })
  const all = [itau, etf, reit]
  const ids = (over: Partial<typeof NO_STOCK_FILTER>) =>
    filterStocks(all, { ...NO_STOCK_FILTER, ...over }).map((p) => p.asset_id)

  it('adds up the values of one filter and narrows by the others', () => {
    expect(ids({})).toEqual(['itau', 'etf', 'reit'])
    expect(ids({ type: ['stock', 'reit'] })).toEqual(['itau', 'reit'])
    expect(ids({ type: ['stock', 'reit'], wallet: ['XP'] })).toEqual(['itau'])
  })

  it('searches the code and the name, whatever the case or accents', () => {
    expect(ids({ search: ' itau ' })).toEqual(['itau'])
    expect(ids({ search: 'hash11' })).toEqual(['etf'])
    // The ".SA" of Yahoo is not shown, so it does not match either.
    expect(ids({ search: '.sa' })).toEqual([])
  })

  it('drops a choice that no holding has any more and keeps the rest', () => {
    const chosen = { search: 'x', class: [], type: ['etf', 'stock'], wallet: ['Gone'], currency: [] }
    expect(currentStockFilter([itau], chosen)).toEqual({ search: 'x', class: [], type: ['stock'], wallet: [], currency: [] })
  })
})

describe('profitInPrimary', () => {
  it('is the converted value minus the converted cost, or unknown without one of them', () => {
    expect(profitInPrimary(position('a', { invested_primary: '8662.65', value_primary: '7784.19' }))).toBeCloseTo(-878.46)
    expect(profitInPrimary(position('b', { invested_primary: null }))).toBeNull()
    expect(profitInPrimary(position('c', { value_primary: null }))).toBeNull()
  })
})

describe('resultTotals', () => {
  it("adds up today's result in the primary currency against the previous close", () => {
    const totals = resultTotals([
      position('a', { day_change_primary: '20.00', value_primary: '120.00', price_date: '2026-12-14' }),
      position('b', { day_change_primary: '-10.00', value_primary: '80.00', price_date: '2026-12-15' }),
      position('c', { day_change_primary: '0.00', value_primary: '50.00' }),
    ], 'day')
    // 10 on what was worth 100 + 90 + 50 at the previous close.
    expect(totals.amount).toBe(10)
    expect(totals.pct).toBeCloseTo((10 / 240) * 100)
    expect([totals.up, totals.down, totals.date, totals.missing, totals.empty])
      .toEqual([1, 1, '2026-12-15', 0, false])
  })

  it('leaves a holding that did not trade out of the day only', () => {
    const held = [
      position('b3', { day_change_primary: '0.00', outside_session: true, week_change_primary: '20.00', price_date: '2026-12-30' }),
      position('ny', { day_change_primary: '-10.00', week_change_primary: '-10.00', value_primary: '90.00', price_date: '2026-12-31' }),
    ]
    expect(resultTotals(held, 'day')).toMatchObject({
      amount: -10, pct: -10, up: 0, down: 1, date: '2026-12-31', outsideSession: 1, missing: 0, empty: false,
    })
    expect(resultTotals(held, 'week')).toMatchObject({ amount: 10, outsideSession: 0 })
    // With only that one on screen, nothing moved.
    expect(resultTotals(held.slice(0, 1), 'day')).toMatchObject({ amount: 0, pct: 0, outsideSession: 1, empty: false })
  })

  it('leaves a holding with no quote or rate out and says so', () => {
    const totals = resultTotals([
      position('a', { day_change_primary: '20.00' }),
      position('b', { day_change_primary: null }),
    ], 'day')
    expect(totals.amount).toBe(20)
    expect(totals.missing).toBe(1)
    expect(resultTotals([position('b')], 'day').empty).toBe(true)
  })
  it('reads each period from its own change', () => {
    const held = [position('a', {
      week_change_primary: '20.00', month_change_primary: '-20.00', year_change_primary: null, value_primary: '120.00',
    })]
    expect(resultTotals(held, 'week')).toMatchObject({ amount: 20, pct: 20, up: 1, down: 0, missing: 0 })
    expect(resultTotals(held, 'month')).toMatchObject({ amount: -20, up: 0, down: 1 })
    expect(resultTotals(held, 'year')).toMatchObject({ missing: 1, empty: true })
  })

  it('adds what the same holdings paid in the period', () => {
    const held = [
      position('a', { month_change_primary: '-20.00', month_payouts_primary: '5.00', value_primary: '80.00' }),
      position('b', { month_change_primary: '0.00', month_payouts_primary: '0.00', value_primary: '100.00' }),
      // With no result to add it to, its payout stays out too.
      position('c', { month_change_primary: null, month_payouts_primary: '9.00' }),
    ]
    expect(resultTotals(held, 'month')).toMatchObject({
      amount: -20, pct: -10, payouts: 5, withPayouts: -15, withPayoutsPct: -7.5,
    })
  })

  it('has no result with payouts for the day, nor when one of them has no rate', () => {
    const held = [
      position('a', { day_change_primary: '1.00', week_change_primary: '1.00', week_payouts_primary: '5.00' }),
      position('b', { day_change_primary: '1.00', week_change_primary: '1.00', week_payouts_primary: null }),
    ]
    const none = { payouts: null, withPayouts: null, withPayoutsPct: null }
    expect(resultTotals(held, 'day')).toMatchObject({ amount: 2, ...none })
    expect(resultTotals(held, 'week')).toMatchObject({ amount: 2, ...none })
  })
})
