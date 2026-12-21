/**
 * The calendar reads the list's filters and accounts (lib/calendar-filters),
 * and says its daily balance is still the accounts' when a filter is on.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'

import TransactionsPage from '@/pages/transactions'
import { renderWithProviders } from '@/test/utils'
import type { Account } from '@/types'

const viewport = vi.hoisted(() => ({ mobile: false }))
const api = vi.hoisted(() => ({
  transactions: { list: vi.fn(), calendar: vi.fn(), update: vi.fn(), delete: vi.fn(), create: vi.fn() },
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
  timezones: { list: vi.fn() },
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
  timezones: api.timezones,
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


const account = (id: string, name: string) =>
  ({ id, name, display_name: null, type: 'checking', currency: 'BRL' }) as Account

beforeEach(() => {
  vi.clearAllMocks()
  vi.setSystemTime(new Date('2026-04-20T12:00:00'))
  api.transactions.list.mockResolvedValue({ items: [], total: 0, page: 1, limit: 50 })
  api.transactions.calendar.mockResolvedValue({ month: '2026-04', currency: 'BRL', account_ids: null, days: [] })
  api.categories.list.mockResolvedValue([])
  api.categories.listIncludingHidden.mockResolvedValue([])
  api.categoryGroups.list.mockResolvedValue([])
  api.accounts.list.mockResolvedValue([account('acc-1', 'Itaú'), account('acc-2', 'Inter')])
  api.accounts.linkedCards.mockResolvedValue([])
  api.recurring.list.mockResolvedValue([])
  api.payees.list.mockResolvedValue([])
  api.admin.accountingMode.mockResolvedValue(false)
  api.groups.list.mockResolvedValue([])
  api.reconciliation.suggestions.mockResolvedValue([])
  api.currencies.list.mockResolvedValue([])
  api.settings.attachments.mockResolvedValue(false)
  api.timezones.list.mockResolvedValue([])
})

const NOTE = /The daily balance is still the accounts' balance/

describe('calendar filters', () => {
  it('sends the list filters and every chosen account to the calendar', async () => {
    renderWithProviders(<TransactionsPage />, {
      route: '/transactions?view=calendar&account_id=acc-1,acc-2&category_id=cat-1&type=debit',
      path: '/transactions',
    })

    await waitFor(() => expect(api.transactions.calendar).toHaveBeenCalled())
    const params = api.transactions.calendar.mock.calls.at(-1)?.[0]
    expect(params).toMatchObject({
      account_ids: ['acc-1', 'acc-2'],
      category_ids: ['cat-1'],
      type: 'debit',
    })
    expect(await screen.findByText(NOTE)).toBeInTheDocument()
  })

  it('says nothing about the balance when no filter narrows the calendar', async () => {
    renderWithProviders(<TransactionsPage />, {
      route: '/transactions?view=calendar',
      path: '/transactions',
    })

    await waitFor(() => expect(api.transactions.calendar).toHaveBeenCalled())
    expect(screen.queryByText(NOTE)).not.toBeInTheDocument()
  })
})
