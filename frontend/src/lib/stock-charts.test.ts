import { describe, expect, it } from 'vitest'

import { allocationSlices, dayBars, groupStocks, profitBars, SLICE_COLORS, sliceSlots } from '@/lib/stock-charts'
import type { StockPosition } from '@/lib/stock-market'

function position(ticker: string, over: Partial<StockPosition> = {}): StockPosition {
  return {
    asset_id: ticker, name: ticker, ticker, type: 'stock', logo_url: null, group_id: null,
    wallet_name: 'XP', currency: 'BRL', units: '10', average_price: '10', price: '12',
    day_change_pct: null, price_date: null, quoted_at: null, is_saved_price: false,
    invested: '100.00', value: '120.00', profit: '20.00', profit_pct: '20.00',
    invested_primary: '100.00', value_primary: '120.00', value_usd: '24.00',
    payouts: '0.00', payouts_primary: '0.00', ...over,
  }
}
const worth = (ticker: string, value: number, invested: number | null = 100) => position(ticker, {
  value: String(value), value_primary: String(value),
  invested: invested == null ? null : String(invested),
  invested_primary: invested == null ? null : String(invested),
})
const usd = position('VOO', {
  type: 'etf', wallet_name: 'Avenue', currency: 'USD', invested: '100', value: '90',
  invested_primary: '500', value_primary: '450',
})

describe('groupStocks', () => {
  it('adds up by type in the primary currency when currencies mix', () => {
    const { currency, groups, partial } = groupStocks([position('A.SA'), position('B.SA'), usd], 'type', 'BRL')
    expect(currency).toBe('BRL')
    expect(partial).toBe(false)
    expect(groups).toEqual([
      { key: 'etf', value: 450, invested: 500, profit: -50, profitPct: -10, payouts: 0 },
      { key: 'stock', value: 240, invested: 200, profit: 40, profitPct: 20, payouts: 0 },
    ])
  })

  it('keeps the own currency when it is the only one', () => {
    expect(groupStocks([usd], 'wallet', 'BRL')).toMatchObject({
      currency: 'USD', groups: [{ key: 'Avenue', value: 90, profit: -10 }],
    })
  })

  it('joins one asset held at two brokers', () => {
    const { groups } = groupStocks([position('A.SA'), position('A.SA', { wallet_name: 'Rico' })], 'asset', 'BRL')
    expect(groups).toMatchObject([{ key: 'A', value: 240, invested: 200 }])
  })

  it('counts no profit for a missing cost, and leaves out what has no value', () => {
    const unpriced = position('C', { value: null, value_primary: null })
    const { groups, partial } = groupStocks([worth('A', 50, null), unpriced], 'asset', 'BRL')
    expect(partial).toBe(true)
    expect(groups).toEqual([{ key: 'A', value: 50, invested: null, profit: null, profitPct: null, payouts: null }])
  })
})

describe('allocationSlices', () => {
  const many = (count: number) =>
    groupStocks(Array.from({ length: count }, (_, i) => worth(`T${i}`, 100 - i)), 'asset', 'BRL').groups

  it('compares the share today with the share of the cost', () => {
    const { groups } = groupStocks([worth('A', 300), worth('B', 100), worth('C', 100, null)], 'asset', 'BRL')
    expect(allocationSlices(groups)).toMatchObject([
      { key: 'A', share: 60, investedShare: 50 },
      { key: 'B', share: 20, investedShare: 50 },
      { key: 'C', share: 20, investedShare: null },
    ])
  })

  it('gives every group its slice, and its colour while there are any left', () => {
    const all = many(10)
    const slices = allocationSlices(all)
    expect(slices.map(({ key }) => key)).toEqual(all.map(({ key }) => key))
    expect(new Set([...sliceSlots(all, slices).values()].map((slot) => SLICE_COLORS[slot])).size).toBe(10)
    // Plain values, all different: a theme cannot give two assets one colour.
    expect(SLICE_COLORS.every((color) => /^#[0-9A-F]{6}$/.test(color))).toBe(true)
    expect(new Set(SLICE_COLORS).size).toBe(SLICE_COLORS.length)
    const crowd = many(SLICE_COLORS.length + 2)
    expect(sliceSlots(crowd, allocationSlices(crowd)).size).toBe(SLICE_COLORS.length)
    expect(allocationSlices([])).toEqual([])
  })

  it('keeps the colour of what a filter leaves on screen', () => {
    const all = many(10)
    const before = sliceSlots(all, allocationSlices(all))
    const left = all.filter(({ key }) => ['T2', 'T5', 'T9'].includes(key))
    const after = sliceSlots(all, allocationSlices(left))
    expect(after.get('T2')).toBe(before.get('T2'))
    expect(after.get('T5')).toBe(before.get('T5'))
    expect(new Set(after.values()).size).toBe(3)
  })
})

describe('profitBars', () => {
  const { groups } = groupStocks([worth('A', 150), worth('B', 50), worth('C', 1200, 1000), worth('D', 9, null)], 'asset', 'BRL')

  it('runs from the biggest gain to the biggest loss around zero', () => {
    const { bars, zero } = profitBars(groups, 'amount')
    expect(bars.map(({ key, amount }) => [key, amount])).toEqual([['C', 200], ['A', 50], ['B', -50]])
    expect(zero).toBe(20)
    expect(bars[0]).toMatchObject({ start: 20, size: 80 })
    expect(bars[2]).toMatchObject({ start: 0, size: 20 })
  })

  it('adds what was paid when asked, which can turn a loss into a gain', () => {
    const { groups } = groupStocks([
      position('A', { value: '90', payouts: '25' }), position('B', { value: '110', payouts: '5' }),
    ], 'asset', 'BRL')
    const amounts = (unit: 'amount' | 'percent', measure: 'profit' | 'withPayouts') =>
      profitBars(groups, unit, measure).bars.map(({ key, amount }) => [key, amount])
    expect(amounts('amount', 'profit')).toEqual([['B', 10], ['A', -10]])
    expect(amounts('amount', 'withPayouts')).toEqual([['A', 15], ['B', 15]])
    expect(amounts('percent', 'withPayouts')).toEqual([['A', 15], ['B', 15]])
  })

  it('says so when a payout has no exchange rate', () => {
    const { groups, partial } = groupStocks([position('A', { payouts: null })], 'asset', 'BRL')
    expect(partial).toBe(true)
    expect(groups).toMatchObject([{ profit: 20, payouts: 0 }])
  })

  it('orders by the percentage when asked', () => {
    expect(profitBars(groups, 'percent').bars.map(({ key }) => key)).toEqual(['A', 'C', 'B'])
  })

  it('draws nothing long when nothing moved', () => {
    expect(profitBars(groupStocks([worth('A', 100)], 'asset', 'BRL').groups, 'amount').bars[0].size).toBe(0)
  })
})

describe('dayBars', () => {
  it('adds up each group in its own currency, biggest gain first, on a scale holding zero', () => {
    const { currency, bars, zero, partial } = dayBars([
      position('A', { type: 'stock', day_change: '30.00', value: '130.00' }),
      position('B', { type: 'stock', day_change: '-10.00', value: '90.00' }),
      position('C', { type: 'etf', day_change: '-20.00', value: '80.00' }),
      position('D', { type: 'fii', day_change: null }),
    ], 'type', 'BRL')
    expect(currency).toBe('BRL')
    expect(partial).toBe(true)
    expect(bars.map((bar) => [bar.key, bar.amount])).toEqual([['stock', 20], ['etf', -20]])
    expect(bars[0].pct).toBeCloseTo(10)
    expect(bars[1].pct).toBeCloseTo(-20)
    expect(zero).toBe(50)
  })

  it('draws only the latest session, without calling the rest missing', () => {
    const { bars, partial } = dayBars([
      position('A', { day_change: '0.00', outside_session: true }),
      position('B', { day_change: '5.00' }),
    ], 'asset', 'BRL')
    expect(bars.map((bar) => bar.key)).toEqual(['B'])
    expect(partial).toBe(false)
  })

  it('takes the converted result for holdings in another currency', () => {
    const { currency, bars } = dayBars([
      position('A', { day_change: '10.00', day_change_primary: '10.00' }),
      { ...usd, day_change: '5.00', day_change_primary: '25.00' },
    ], 'asset', 'BRL')
    expect(currency).toBe('BRL')
    expect(bars.map((bar) => [bar.key, bar.amount])).toEqual([['VOO', 25], ['A', 10]])
  })
})
