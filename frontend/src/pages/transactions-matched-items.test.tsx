/**
 * A row a search found by an item of the purchase says which item it was, in
 * the table and in the phone rows (ADR F0035).
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, within } from '@testing-library/react'

import TransactionsPage from '@/pages/transactions'
import { renderWithProviders } from '@/test/utils'
import type { Account, Transaction } from '@/types'

const viewport = vi.hoisted(() => ({ mobile: false }))
const api = vi.hoisted(() => ({
  transactions: { list: vi.fn(), update: vi.fn(), delete: vi.fn(), create: vi.fn() },
  categories: { list: vi.fn(), listIncludingHidden: vi.fn() },
  categoryGroups: { list: vi.fn() },
  accounts: {
    get: vi.fn(), list: vi.fn(), bills: vi.fn(), summary: vi.fn(),
    update: vi.fn(), runningBalance: vi.fn(), linkedCards: vi.fn(),
  },
  recurring: { list: vi.fn() },
  payees: { list: vi.fn() },
  admin: { accountingMode: vi.fn() },
  groups: { get: vi.fn(), list: vi.fn() },
  rules: { create: vi.fn() },
  reconciliation: { suggestions: vi.fn() },
  currencies: { list: vi.fn() },
  settings: { attachments: vi.fn() },
}))

vi.mock('@/lib/api', () => ({
  transactions: api.transactions,
  categories: api.categories,
  categoryGroups: api.categoryGroups,
  accounts: api.accounts,
  recurring: api.recurring,
  payees: api.payees,
  admin: api.admin,
  groups: api.groups,
  rules: api.rules,
  reconciliation: api.reconciliation,
  currencies: api.currencies,
  settings: api.settings,
}))
vi.mock('@/hooks/use-mobile', () => ({ useIsMobile: () => viewport.mobile }))
vi.mock('@/hooks/use-display-locale', () => ({
  useDisplayLocale: () => 'en-US',
  useDateLocale: () => 'en-US',
  useDisplayLocaleSettled: () => true,
}))
vi.mock('@/hooks/use-privacy-mode', () => ({
  usePrivacyMode: () => ({ mask: (value: string) => value, privacyMode: false, MASK: '***' }),
}))
vi.mock('@/contexts/auth-context', () => ({
  useAuth: () => ({ user: { id: 'user-1', preferences: { currency_display: 'BRL' } } }),
}))
vi.mock('@/contexts/workspace-context', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/contexts/workspace-context')>()
  return { ...actual, useWorkspace: () => ({ canWrite: true, hasModule: () => true }) }
})
vi.mock('@/contexts/collection-filter-context', () => ({
  useCollectionFilter: () => ({
    collections: [], activeCollectionId: null, activeCollection: null,
    setActiveCollectionId: () => {}, activeAccountIds: null, activeWalletIds: null,
  }),
}))

function tx(over: Partial<Transaction> & { id: string; description: string }): Transaction {
  return {
    user_id: 'user-1', account_id: 'acc-1', category_id: null, category: null,
    external_id: null, original_description: null, amount: 1, currency: 'BRL',
    date: '2026-04-05', type: 'debit', source: 'manual', status: 'posted',
    payee: null, payee_id: null, payee_name: null, notes: null,
    transfer_pair_id: null, transfer_counterpart: null, amount_primary: null,
    fx_rate_used: null, fx_fallback: false, installment_number: null,
    total_installments: null, installment_total_amount: null,
    installment_purchase_date: null, installment_series_id: null, bill_id: null,
    effective_bill_date: null, splits: [], is_ignored: false,
    ...over,
    reporting_date_override: over.reporting_date_override ?? null,
  }
}

const account = (id: string, name: string) =>
  ({ id, name, display_name: null, type: 'credit_card', currency: 'BRL' }) as Account

const item = (description: string, amount: string | null, currency = 'BRL') => ({ description, amount, currency })

const rows: Transaction[] = [
  tx({
    id: 'tx-1', description: 'Online shop', matched_item_count: 5,
    matched_items: [item('SHAMPOO 400ML', '28.90'), item('SHAMPOO KIDS', null), item('SHAMPOO TRAVEL', '3.50', 'USD')],
  }),
  tx({ id: 'tx-2', description: 'Shampoo store', matched_items: [], matched_item_count: 0 }),
]

beforeEach(() => {
  vi.clearAllMocks()
  vi.setSystemTime(new Date('2026-04-20T12:00:00'))
  api.transactions.list.mockResolvedValue({ items: rows, total: rows.length, page: 1, limit: 50 })
  api.categories.list.mockResolvedValue([])
  api.categories.listIncludingHidden.mockResolvedValue([])
  api.categoryGroups.list.mockResolvedValue([])
  api.accounts.list.mockResolvedValue([account('acc-1', 'Ultra')])
  api.accounts.linkedCards.mockResolvedValue([])
  api.recurring.list.mockResolvedValue([])
  api.payees.list.mockResolvedValue([])
  api.admin.accountingMode.mockResolvedValue(false)
  api.groups.list.mockResolvedValue([])
  api.reconciliation.suggestions.mockResolvedValue([])
  api.currencies.list.mockResolvedValue([])
  api.settings.attachments.mockResolvedValue(false)
})

describe.each([
  ['table', false],
  ['phone list', true],
])('the items a search found in the transactions %s', (_name, mobile) => {
  beforeEach(() => {
    viewport.mobile = mobile
  })

  it('names them with their prices, only on the row they are in', async () => {
    renderWithProviders(<TransactionsPage />, { route: '/transactions?q=shampoo', path: '/transactions' })

    const found = within(await screen.findByRole('list', { name: 'Purchase items' }))
    expect(found.getAllByRole('listitem').map((row) => row.textContent)).toEqual([
      'SHAMPOO 400ML · R$28.90', 'SHAMPOO KIDS', 'SHAMPOO TRAVEL · $3.50', 'and 2 more',
    ])
    // The table's cells forbid wrapping: a long name must not run over the next columns.
    expect(found.getByText('SHAMPOO 400ML')).toHaveClass('whitespace-normal', 'min-w-0')
    expect(screen.getByText('Shampoo store')).toBeInTheDocument()
  })
})
