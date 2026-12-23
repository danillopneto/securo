/**
 * The transactions list says which card of the account made each purchase:
 * its label and ending, in the table and in the phone rows.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { screen } from '@testing-library/react'

import TransactionsPage from '@/pages/transactions'
import { renderWithProviders } from '@/test/utils'
import type { Account, AccountCard, Transaction } from '@/types'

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

// The same ending on two accounts: a label must not leak to the other one.
const cards: AccountCard[] = [
  { id: 'card-1', account_id: 'acc-1', masked_number: '0223', label: 'Ana' },
  { id: 'card-2', account_id: 'acc-1', masked_number: '0239', label: null },
  { id: 'card-3', account_id: 'acc-2', masked_number: '0223', label: null },
]

const rows: Transaction[] = [
  tx({ id: 'tx-1', description: 'Labelled', card_masked_number: '0223' }),
  tx({ id: 'tx-2', description: 'Unlabelled', card_masked_number: '0239' }),
  tx({ id: 'tx-3', description: 'Other account', account_id: 'acc-2', card_masked_number: '0223' }),
  tx({ id: 'tx-4', description: 'No card', card_masked_number: null }),
]

beforeEach(() => {
  vi.clearAllMocks()
  vi.setSystemTime(new Date('2026-04-20T12:00:00'))
  api.transactions.list.mockResolvedValue({ items: rows, total: rows.length, page: 1, limit: 50 })
  api.categories.list.mockResolvedValue([])
  api.categories.listIncludingHidden.mockResolvedValue([])
  api.categoryGroups.list.mockResolvedValue([])
  api.accounts.list.mockResolvedValue([account('acc-1', 'Ultra'), account('acc-2', 'Basic')])
  api.accounts.linkedCards.mockResolvedValue(cards)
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
])('the card in the transactions %s', (_name, mobile) => {
  beforeEach(() => {
    viewport.mobile = mobile
  })

  it('shows the label and ending, only the ending, or nothing', async () => {
    renderWithProviders(<TransactionsPage />, { route: '/transactions', path: '/transactions' })

    expect(await screen.findByText('Ana · Ending 0223')).toBeInTheDocument()
    expect(screen.getByText('Ending 0239')).toBeInTheDocument()
    expect(screen.getByText('Ending 0223')).toBeInTheDocument()
    expect(screen.getByText('No card')).toBeInTheDocument()
    expect(screen.getAllByText(/Ending/)).toHaveLength(3)
  })

  it('still shows the endings when the cards cannot be loaded', async () => {
    api.accounts.linkedCards.mockRejectedValue(new Error('offline'))
    renderWithProviders(<TransactionsPage />, { route: '/transactions', path: '/transactions' })

    expect(await screen.findAllByText('Ending 0223')).toHaveLength(2)
  })
})
