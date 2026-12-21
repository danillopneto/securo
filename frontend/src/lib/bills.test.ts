import { describe, expect, it, vi } from 'vitest'

vi.mock('@/lib/api', () => ({ default: {} }))

import { filterBills, payableTogether, shareOut, targetOf, type Bill } from './bills'

function bill(over: Partial<Bill>): Bill {
  return {
    key: 'b:1',
    source: 'one_off',
    recurring_id: null,
    bill_id: '1',
    description: 'Water',
    counterparty: null,
    direction: 'pay',
    due_date: '2026-03-10',
    amount: '100.00',
    currency: 'BRL',
    paid_amount: '0',
    remaining: '100.00',
    status: 'open',
    overdue: false,
    responsible_user_id: null,
    account_id: null,
    category_id: null,
    notes: null,
    payments: [],
    ...over,
  }
}

describe('shareOut', () => {
  it('fills each bill in order until the money runs out', () => {
    const bills = [bill({ key: 'a', remaining: '60.10' }), bill({ key: 'b', remaining: '50.00' }), bill({ key: 'c' })]
    expect(shareOut(100, bills)).toEqual({ a: 60.1, b: 39.9, c: 0 })
  })

  it('stays exact in cents', () => {
    const bills = [bill({ key: 'a', remaining: '0.10' }), bill({ key: 'b', remaining: '0.20' })]
    expect(shareOut(0.3, bills)).toEqual({ a: 0.1, b: 0.2 })
  })

  it('leaves the rest of the transaction free when the bills owe less', () => {
    expect(shareOut(500, [bill({ key: 'a', remaining: '42.50' })])).toEqual({ a: 42.5 })
  })
})

describe('payableTogether', () => {
  it('keeps only open bills of the same direction and currency', () => {
    const items = [
      bill({ key: 'open' }),
      bill({ key: 'partial', status: 'partial' }),
      bill({ key: 'paid', status: 'paid' }),
      bill({ key: 'skipped', status: 'skipped' }),
      bill({ key: 'receive', direction: 'receive' }),
      bill({ key: 'usd', currency: 'USD' }),
    ]
    expect(payableTogether(items, 'pay', 'BRL').map((b) => b.key)).toEqual(['open', 'partial'])
  })
})

describe('filterBills', () => {
  const items = [bill({ key: 'p' }), bill({ key: 'r', direction: 'receive' })]

  it('shows everything for all', () => {
    expect(filterBills(items, 'all')).toHaveLength(2)
  })

  it('narrows to one direction', () => {
    expect(filterBills(items, 'receive').map((b) => b.key)).toEqual(['r'])
  })
})

describe('targetOf', () => {
  it('names a one-off by its id and an occurrence by its recurring item and date', () => {
    expect(targetOf(bill({}))).toEqual({ bill_id: '1' })
    expect(targetOf(bill({ bill_id: null, recurring_id: 'rec', source: 'recurring' }))).toEqual({
      recurring_id: 'rec',
      due_date: '2026-03-10',
    })
  })
})
