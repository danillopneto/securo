import { describe, expect, it } from 'vitest'

import {
  buildHistory, judge, leadingPrice, planList, shownPrices, type MarketPrice, type MarketProduct, type Paid, type Period,
} from './supermarket-prices'

function price(market: string, amount: string, over: Partial<MarketPrice> = {}): MarketPrice {
  return {
    market, market_name: market, name: 'X', price: amount, normal_price: null, currency: 'BRL', unit: 'UN', per_measure: null,
    measure: null, club: false, current: true, valid_until: null, last_seen_on: '2027-01-10', flyer_url: null, ...over,
  }
}
const product = (id: string, ...prices: MarketPrice[]): MarketProduct => ({ id, name: id, prices })
const period = (market: string, amount: string, from: string, to: string, unit: 'KG' | 'UN' = 'UN'): Period => ({
  market, market_name: market, unit, price: amount, club: false, first_seen_on: from, last_seen_on: to, flyer_url: null,
})
const paid = (date: string): Paid => ({ date, price: '9.00', currency: 'BRL', description: 'X', shop: 'S' })

describe('judge', () => {
  const exact = (...prices: MarketPrice[]) => [{ ...product('a', ...prices), exact: true }]

  it('says how much is saved elsewhere, to the cent', () => {
    expect(judge(exact(price('costa', '23.99')), 29.9, null)).toMatchObject({ kind: 'cheaper', saves: 5.91 })
  })
  it('leaves out the supermarket the person is in', () => {
    const offers = exact(price('costa', '20.00'), price('tatico', '25.00'))
    expect(judge(offers, 24, 'costa')).toMatchObject({ kind: 'here', best: { market: 'tatico' } })
  })
  it('goes only by offers of today, of the product itself, in one unit', () => {
    expect(judge(exact(price('costa', '1.00', { current: false })), 24, null).kind).toBe('none')
    expect(judge([{ ...product('a', price('costa', '1.00')), exact: false }], 24, null).kind).toBe('none')
    expect(judge(exact(price('costa', '1.00'), price('tatico', '2.00', { unit: 'KG' })), null, null).kind).toBe('none')
    expect(judge(exact(price('costa', '1.00')), null, null).kind).toBe('lowest')
  })
})

it('leads with today, or else with the last price seen', () => {
  const old = price('costa', '1.00', { current: false, last_seen_on: '2026-08-01' })
  const newer = price('tatico', '3.00', { current: false, last_seen_on: '2026-12-01' })
  expect(leadingPrice(product('a', price('cerrado', '5.00'), old)).market).toBe('cerrado')
  expect(leadingPrice(product('a', old, newer)).market).toBe('tatico')
})

it('leaves out a supermarket\'s old price when it has a newer one', () => {
  const old = (day: string) => price('costa', '2.00', { current: false, last_seen_on: day })
  const today = price('costa', '3.00')
  expect(shownPrices(product('a', today, old('2026-12-31')))).toEqual([today])
  expect(shownPrices(product('a', old('2026-12-31'), old('2026-11-01')))).toEqual([old('2026-12-31')])
})

describe('buildHistory', () => {
  const build = (periods: Period[], range: '1m' | 'max' = 'max', bought: Paid[] = []) =>
    buildHistory({ periods, paid: bought, prices: [price('costa', '1.00')] }, range, '2027-01-10')

  it('keeps the last price seen, and the day, while there is no offer', () => {
    const { days, series: [costa] } = build([
      period('costa', '10.00', '2027-01-05', '2027-01-06'), period('costa', '8.00', '2027-01-09', '2027-01-10'),
    ])
    expect(days[0]).toBe('2027-01-05')
    expect(costa.points.map((point) => point && [point.price, point.seenOn])).toEqual([
      [10, null], [10, null], [10, '2027-01-06'], [10, '2027-01-06'], [8, null], [8, null],
    ])
    expect([costa.first, costa.last, costa.lowest, costa.highest]).toEqual([10, 8, 8, 10])
  })

  it('starts a shorter period from the price that stood then, and a newer supermarket where it begins', () => {
    const { days, series } = build([
      period('costa', '10.00', '2026-07-01', '2026-07-05'), period('tatico', '9.00', '2027-01-09', '2027-01-10'),
    ], '1m')
    expect(days).toHaveLength(31)
    expect(series[0].points[0]).toEqual({ price: 10, seenOn: '2026-07-05' })
    expect(series[1].points[0]).toBeNull()
  })

  it('never mixes the price of a kilo with that of a unit, and counts the lowest of two names', () => {
    const { series } = build([
      period('costa', '10.00', '2027-01-09', '2027-01-10'), period('costa', '9.00', '2027-01-09', '2027-01-10'),
      period('tatico', '50.00', '2027-01-09', '2027-01-10', 'KG'),
    ])
    expect(series.map((one) => [one.market, one.last])).toEqual([['costa', 9]])
  })

  it('draws one day alone, and only what was paid in the period', () => {
    const { days, paid: marks } = build(
      [period('costa', '10.00', '2027-01-10', '2027-01-10')], 'max', [paid('2026-01-01'), paid('2027-01-10')])
    expect(days).toEqual(['2027-01-09', '2027-01-10'])
    expect(marks.map((mark) => mark.index)).toEqual([1])
  })
})

describe('planList', () => {
  const coffee = product('coffee', price('costa', '23.99'), price('cerrado', '29.99'))
  const oil = product('oil', price('cerrado', '7.69'))
  const beans = product('beans', price('costa', '6.00', { current: false }))

  it('splits by where each is cheapest', () => {
    const { groups, none } = planList([coffee, oil, beans], 'cheapest')
    expect(groups.map((group) => [group.market, group.total])).toEqual([['cerrado', 7.69], ['costa', 23.99]])
    expect(none).toEqual([beans])
  })
  it('puts first the supermarket with the most of the list, and says what each misses', () => {
    const { groups } = planList([coffee, oil, beans], 'single')
    expect(groups.map((group) => [group.market, group.total, group.missing.length])).toEqual([['cerrado', 37.68, 0], ['costa', 23.99, 1]])
  })
})
