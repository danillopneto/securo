import { describe, expect, it, vi } from 'vitest'

vi.mock('@/lib/api', () => ({ default: {} }))

import {
  currentPayoutFilter, filterPayouts, firstPayoutDay, NO_PAYOUT_FILTER, NO_WALLET, payoutBuckets, payoutName, payoutsBetween, payoutTotal, receivedByAsset, type Payout,
} from '@/lib/payouts'

const row = (date: string, amount: string | null, over: Partial<Payout> = {}) =>
  ({ date, amount_primary: amount, code: 'ABCD11', name: 'ABCD11 - PÁTRIA LOG', user_id: 'a', kind: 'yield', asset_class: 'reit', ...over }) as Payout

describe('payouts', () => {
  it('finds by code or name, whatever the accents', () => {
    const items = [row('2026-01-01', '1'), row('2026-01-01', '1', { code: 'XYZ', name: 'XYZ' })]
    expect(filterPayouts(items, { ...NO_PAYOUT_FILTER, search: ' patria ' })).toEqual([items[0]])
    expect(filterPayouts(items, { ...NO_PAYOUT_FILTER, search: 'xyz' })).toEqual([items[1]])
  })

  it('finds by wallet, and what is in none', () => {
    const items = [
      row('2026-01-01', '1', { wallets: ['Broker A', 'Broker B'] }), row('2026-01-01', '1', { wallets: ['Broker C'] }),
      row('2026-01-01', '1', { wallets: [] }),
    ]
    const by = (...wallet: string[]) => filterPayouts(items, currentPayoutFilter(items, { ...NO_PAYOUT_FILTER, wallet }))
    expect(by('Broker B')).toEqual([items[0]])
    expect(by('Broker B', NO_WALLET)).toEqual([items[0], items[2]])
    // A wallet that is gone filters nothing.
    expect(by('Gone')).toEqual(items)
  })

  it('keeps months that paid nothing and adds up exactly', () => {
    const items = [row('2026-03-31', '0.10'), row('2026-03-01', '0.20'), row('2026-01-15', '5'), row('2025-12-31', '9')]
    expect(payoutBuckets(items, { from: '2026-01-01', to: '2026-03-31' }, 'monthly').map(({ from, total }) => [from, total]))
      .toEqual([['2026-01-01', 5], ['2026-02-01', 0], ['2026-03-01', 0.3]])
    // A week that starts before the window only counts the days inside it.
    expect(payoutBuckets(items, { from: '2026-01-01', to: '2026-01-04' }, 'weekly'))
      .toEqual([{ from: '2025-12-29', to: '2026-01-04', total: 0, assets: [] }])
    expect(payoutTotal(payoutsBetween(items, { from: '2026-03-01', to: '2026-03-31' }))).toBe(0.3)
    expect(payoutTotal([row('2026-01-01', null)])).toBe(0)
    expect(firstPayoutDay(items)).toBe('2025-12-31')
    expect(firstPayoutDay([])).toBeNull()
  })

  it('says what each asset paid, largest first', () => {
    const items = [
      row('2026-01-02', '0.10'), row('2026-01-20', '0.20'), row('2026-01-05', '7', { code: 'XYZ' }),
      row('2026-01-06', null, { code: 'NORATE' }), row('2026-02-01', '1'),
    ]
    expect(payoutBuckets(items, { from: '2026-01-01', to: '2026-02-28' }, 'monthly').map(({ assets }) => assets))
      .toEqual([[{ key: 'XYZ', value: 7 }, { key: 'ABCD11', value: 0.3 }], [{ key: 'ABCD11', value: 1 }]])
    expect(receivedByAsset(items)).toEqual([{ key: 'XYZ', value: 7 }, { key: 'ABCD11', value: 1.3 }])
  })

  it('does not repeat the code in the name', () => {
    expect(payoutName({ code: 'XYZ', name: 'XYZ - AN ETF' })).toBe('AN ETF')
    expect(payoutName({ code: 'XYZ', name: 'XYZ' })).toBeNull()
    expect(payoutName({ code: '24X', name: 'CRI - 24X - SEC' })).toBe('CRI - 24X - SEC')
  })
})
