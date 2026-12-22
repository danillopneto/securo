import { describe, expect, it, vi } from 'vitest'

vi.mock('@/lib/api', () => ({ default: {} }))

import {
  NO_BILL_QUERY, NOBODY, filterBills, installmentLabel, payeesOf, payableTogether, queryBills, readInstallment,
  partInstallment, shareOut, targetOf, totalsOf, transactionLink,
  type Bill,
} from './bills'

function bill(over: Partial<Bill>): Bill {
  return {
    key: 'b:1',
    source: 'one_off',
    recurring_id: null,
    bill_id: '1',
    description: 'Water',
    payee_id: null,
    payee_name: null,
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
    installment_number: null,
    installment_total: null,
    card_open: false,
    on_card: null,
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

describe('queryBills', () => {
  const items = [
    bill({ key: 'water', description: 'Conta de água', payee_id: 'p-saneago', payee_name: 'Saneago', responsible_user_id: 'ana', overdue: true }),
    bill({ key: 'rent', description: 'Rent', payee_id: 'p-bia', payee_name: 'Bia', direction: 'receive', status: 'partial' }),
    bill({ key: 'gym', description: 'Gym', notes: 'annual plan', status: 'paid', responsible_user_id: 'bia' }),
  ]
  const keys = (query: Partial<typeof NO_BILL_QUERY>) => queryBills(items, { ...NO_BILL_QUERY, ...query }).map((b) => b.key)

  it('shows everything with no filter', () => {
    expect(keys({})).toEqual(['water', 'rent', 'gym'])
  })

  it('searches the description, payee and notes, without accents', () => {
    expect(keys({ search: 'agua' })).toEqual(['water'])
    expect(keys({ search: 'saneago' })).toEqual(['water'])
    expect(keys({ search: 'ANNUAL plan' })).toEqual(['gym'])
  })

  it('treats a late bill as overdue, whatever its status', () => {
    expect(keys({ situations: ['overdue'] })).toEqual(['water'])
    expect(keys({ situations: ['open'] })).toEqual([])
    expect(keys({ situations: ['partial', 'paid'] })).toEqual(['rent', 'gym'])
  })

  it('filters by who looks after it, nobody included', () => {
    expect(keys({ people: ['ana'] })).toEqual(['water'])
    expect(keys({ people: [NOBODY] })).toEqual(['rent'])
  })

  it('filters by where a bill comes from', () => {
    const mixed = [
      bill({ key: 'water', source: 'recurring' }),
      bill({ key: 'rent', source: 'one_off' }),
      bill({ key: 'nubank', source: 'card' }),
    ]
    const of = (sources: string[]) => queryBills(mixed, { ...NO_BILL_QUERY, sources }).map((b) => b.key)
    expect(of([])).toEqual(['water', 'rent', 'nubank'])
    expect(of(['recurring', 'one_off'])).toEqual(['water', 'rent'])
    expect(of(['card'])).toEqual(['nubank'])
  })

  it('narrows with every filter at once', () => {
    expect(keys({ payees: ['p-bia', 'p-saneago'], direction: 'receive' })).toEqual(['rent'])
  })
})

describe('payeesOf', () => {
  it('lists each payee once, sorted by name', () => {
    const saneago = { payee_id: 'p-saneago', payee_name: 'Saneago' }
    const items = [bill(saneago), bill({ payee_id: 'p-bia', payee_name: 'Bia' }), bill(saneago), bill({})]
    expect(payeesOf(items)).toEqual([{ value: 'p-bia', name: 'Bia' }, { value: 'p-saneago', name: 'Saneago' }])
  })
})

describe('totalsOf', () => {
  it('sums the month in one currency as the server does', () => {
    const items = [
      bill({ amount: '100.10', paid_amount: '40.05', status: 'partial' }),
      bill({ amount: '50.00', paid_amount: '0', status: 'paid' }),
      bill({ amount: '30.00', status: 'skipped' }),
      bill({ amount: '70.00', due_date: '2026-02-20', overdue: true }),
      bill({ amount: '9.00', currency: 'USD' }),
      bill({ amount: '200.00', paid_amount: '200.00', direction: 'receive', status: 'paid' }),
    ]
    expect(totalsOf(items, '2026-03-01', 'BRL')).toEqual({
      currency: 'BRL', to_pay: '150.10', paid: '90.05', to_receive: '200.00', received: '200.00',
    })
  })

  it('leaves a bill the bank only scheduled still to pay', () => {
    const items = [bill({ amount: '2618.99', paid_amount: '0', status: 'scheduled' })]
    expect(totalsOf(items, '2026-03-01', 'BRL')).toMatchObject({ to_pay: '2618.99', paid: '0.00' })
  })
})

describe('installments', () => {
  it('labels the installment as the spreadsheet does', () => {
    expect(installmentLabel({ installment_number: 4, installment_total: 12 })).toBe('04/12')
    expect(installmentLabel({ installment_number: 37, installment_total: 350 })).toBe('37/350')
    expect(installmentLabel({ installment_number: 4, installment_total: null })).toBe('4')
    expect(installmentLabel({ installment_number: null, installment_total: null })).toBeNull()
  })

  it('reads what was typed, empty clearing it', () => {
    expect(readInstallment('', '', '2026-03-10')).toEqual({ installment: null })
    expect(readInstallment(' 3 ', '12', '2026-03-10')).toEqual({
      installment: { due_date: '2026-03-10', number: 3, total: 12 },
    })
    expect(readInstallment('3', '', '2026-03-10')).toEqual({
      installment: { due_date: '2026-03-10', number: 3, total: null },
    })
  })

  it('refuses what cannot be saved', () => {
    for (const [number, total] of [['13', '12'], ['0', ''], ['', '12'], ['2,5', ''], ['3', 'x']]) {
      expect(readInstallment(number, total, '2026-03-10')).toBeNull()
    }
  })
})

describe('card bills', () => {
  it('leaves a bill charged on a card out of the totals, the card bill in', () => {
    const totals = totalsOf([
      bill({ key: 'yt', amount: '26.95', on_card: 'Nubank' }),
      bill({ key: 'nu', source: 'card', amount: '817.49' }),
    ], '2026-03-01', 'BRL')
    expect(totals.to_pay).toBe('817.49')
  })

  it('never offers a card bill to pay with a transaction', () => {
    const bills = [bill({ key: 'nu', source: 'card' }), bill({ key: 'water' })]
    expect(payableTogether(bills, 'pay', 'BRL').map((b) => b.key)).toEqual(['water'])
  })
})

describe('a category owed back (ADR F0030)', () => {
  const month = bill({
    key: 'c:rcv:2027-01-08:card', source: 'category', bill_id: null, receivable_id: 'rcv',
    due_date: '2027-01-08', account_id: 'card', description: 'Papai', direction: 'receive',
    parts: [{
      transaction_id: 'tx', date: '2026-12-02', description: 'iFood Gabrielle', amount: '40.00', account_id: 'card',
      pending: false, installment_number: null, installment_total: null, left_out: null, left_out_name: null,
    }],
  })

  it('is paid by its setting, due date and card', () => {
    expect(targetOf(month)).toEqual({ receivable_id: 'rcv', due_date: '2027-01-08', account_id: 'card' })
    expect(targetOf({ ...month, account_id: null })).toEqual({ receivable_id: 'rcv', due_date: '2027-01-08', account_id: null })
  })

  it('can be paid with other bills to receive', () => {
    expect(payableTogether([month], 'receive', 'BRL')).toEqual([month])
  })

  it('is found by the purchases it sums', () => {
    expect(queryBills([month], { ...NO_BILL_QUERY, search: 'gabrielle' })).toEqual([month])
    expect(queryBills([month], { ...NO_BILL_QUERY, sources: ['category'] })).toEqual([month])
  })

  it('counts in the month to receive', () => {
    expect(totalsOf([{ ...month, amount: '40.00' }], '2027-01-01', 'BRL').to_receive).toBe('40.00')
  })

  it('names an installment only when both numbers are known', () => {
    expect(partInstallment({ installment_number: 3, installment_total: 10 })).toBe('3/10')
    expect(partInstallment({ installment_number: 3, installment_total: null })).toBeNull()
  })

  it('links a purchase to its day and account on Transactions', () => {
    expect(transactionLink({ transaction_id: 'tx', date: '2026-12-02', account_id: 'card' }))
      .toBe('/transactions?account_id=card&from=2026-12-02&to=2026-12-02&highlight=tx')
  })
})
