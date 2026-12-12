import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'

import { CategoryMonthsControls, CategoryMonthsReport } from '@/components/reports/CategoryMonthsReport'
import { useCategoryMonthsState } from '@/hooks/use-category-months-state'
import { REPORTS, defaultLayout } from '@/lib/library'
import { monthlyAverage, categoryMonthsSettingsKey, type CategoryMonthsResponse } from '@/lib/category-months'
import { renderWithProviders, t } from '@/test/utils'

const api = vi.hoisted(() => ({
  get: vi.fn(),
  categories: { list: vi.fn() },
  accounts: { list: vi.fn() },
}))

vi.mock('@/lib/api', () => ({
  default: { get: api.get },
  categories: api.categories,
  accounts: api.accounts,
}))

vi.mock('@/hooks/use-display-locale', () => ({
  useDisplayLocale: () => 'en-US',
  useDateLocale: () => 'en-US',
}))

vi.mock('@/contexts/auth-context', () => ({
  useAuth: () => ({ user: { preferences: { currency_display: 'BRL' } } }),
}))

// Mirrors the reports page: one state shared by the header controls and the tab.
function Tab() {
  const state = useCategoryMonthsState()
  return (
    <>
      <CategoryMonthsControls state={state} />
      <CategoryMonthsReport state={state} />
    </>
  )
}

const report: CategoryMonthsResponse = {
  currency: 'USD',
  months: ['2026-07', '2026-08', '2026-09'],
  rows: [
    { category_id: 'div', label: 'Dividends', icon: 'piggy-bank', color: '#22C55E', values: ['10.00', '20.00', '5.00'], total: '35.00' },
  ],
  totals: ['10.00', '20.00', '5.00'],
  total: '35.00',
}

function storeSettings(settings: object) {
  localStorage.setItem(categoryMonthsSettingsKey(null), JSON.stringify(settings))
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(new Date(2026, 8, 12, 12))
  vi.clearAllMocks()
  localStorage.clear()
  api.get.mockResolvedValue({ data: report })
  api.categories.list.mockResolvedValue([
    { id: 'div', name: 'Dividends', icon: 'piggy-bank', color: '#22C55E', is_ignored: false },
    { id: 'skip', name: 'Skipped', icon: 'x', color: '#000000', is_ignored: true },
  ])
  api.accounts.list.mockResolvedValue([
    { id: 'acc-1', name: 'Checking', display_name: null, owner_name: 'Ana' },
  ])
})

afterEach(() => vi.useRealTimers())

describe('the categories-by-month report in the library', () => {
  it('is offered, but waits there instead of joining the default reports', () => {
    expect(REPORTS.map((entry) => entry.id)).toContain('category_months')
    expect(defaultLayout('reports').map((item) => item.id)).not.toContain('category_months')
  })
})

describe('monthlyAverage', () => {
  it('averages only the months before the current one', () => {
    expect(monthlyAverage(['2026-07', '2026-08', '2026-09'], ['10', '20', '5'], '2026-09')).toBe(15)
  })

  it('is zero when no month has closed yet', () => {
    expect(monthlyAverage(['2026-09'], ['5'], '2026-09')).toBe(0)
  })
})

describe('CategoryMonthsReport', () => {
  it('asks for categories before reading anything', async () => {
    renderWithProviders(<Tab />)
    expect(await screen.findByText(t('categoryMonths.chooseCategories'))).toBeInTheDocument()
    expect(api.get).not.toHaveBeenCalled()
  })

  it('reads the chosen categories and lists months newest first with totals', async () => {
    storeSettings({ categoryIds: ['div'], accountIds: [], months: 12 })
    renderWithProviders(<Tab />)

    const table = await screen.findByRole('table')
    expect(api.get).toHaveBeenCalledWith('/reports/category-months', expect.objectContaining({
      params: { month: '2026-09', months: 12, category_ids: ['div'] },
    }))
    const rows = within(table).getAllByRole('row')
    // Header, three months (newest first), footer.
    expect(rows).toHaveLength(5)
    expect(rows[1]).toHaveTextContent('September 2026')
    expect(rows[3]).toHaveTextContent('July 2026')
    expect(rows[4]).toHaveTextContent('$35.00')
    // The running month stays out of the average: (10 + 20) / 2.
    expect(screen.getByText(t('categoryMonths.average')).parentElement).toHaveTextContent('$15.00')
  })

  it('sends the chosen accounts and offers no ignored category', async () => {
    storeSettings({ categoryIds: ['div'], accountIds: ['acc-1'], months: 6 })
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    renderWithProviders(<Tab />)

    await screen.findByRole('table')
    expect(api.get).toHaveBeenCalledWith('/reports/category-months', expect.objectContaining({
      params: { month: '2026-09', months: 6, category_ids: ['div'], account_ids: ['acc-1'] },
    }))

    await user.click(screen.getByRole('button', { name: t('categoryMonths.settings') }))
    expect(await screen.findByRole('checkbox', { name: /Checking \(Ana\)/ })).toBeChecked()
    expect(screen.getByRole('checkbox', { name: /Dividends/ })).toBeChecked()
    expect(screen.queryByRole('checkbox', { name: /Skipped/ })).not.toBeInTheDocument()

    await user.click(screen.getByRole('checkbox', { name: t('categoryMonths.allAccounts') }))
    expect(JSON.parse(localStorage.getItem(categoryMonthsSettingsKey(null)) ?? '{}')).toMatchObject({ accountIds: [] })
  })

  it('opens a month under its row with the transactions behind it, and closes it again', async () => {
    storeSettings({ categoryIds: ['div'], accountIds: ['acc-1'], months: 12 })
    api.get.mockImplementation((url: string) =>
      Promise.resolve({
        data: url.endsWith('/transactions')
          ? {
              currency: 'USD',
              month: '2026-08',
              items: [
                { transaction_id: 't1', date: '2026-08-15', description: 'ACME dividend', account_id: 'acc-1', account_name: 'Checking', category_id: 'div', amount: '22.00' },
                { transaction_id: 't2', date: '2026-08-15', description: 'Tax withheld', account_id: 'acc-1', account_name: 'Checking', category_id: 'div', amount: '-2.00' },
              ],
              total: '20.00',
            }
          : report,
      }),
    )
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    renderWithProviders(<Tab />)

    const august = await screen.findByRole('button', { name: 'August 2026' })
    expect(august).toHaveAttribute('aria-expanded', 'false')
    await user.click(august)

    expect(august).toHaveAttribute('aria-expanded', 'true')
    const detail = await screen.findByRole('region', {
      name: t('categoryMonths.monthDetails', { month: 'August 2026' }),
    })
    expect(await within(detail).findByText('ACME dividend')).toBeInTheDocument()
    expect(within(detail).getByText('Tax withheld')).toBeInTheDocument()
    expect(within(detail).getByText('-$2.00')).toBeInTheDocument()
    // Named as everywhere else: with the owner's name.
    expect(within(detail).getAllByText('Checking (Ana)')).toHaveLength(2)
    expect(api.get).toHaveBeenCalledWith('/reports/category-months/transactions', expect.objectContaining({
      params: { month: '2026-08', category_ids: ['div'], account_ids: ['acc-1'] },
    }))

    await user.click(august)
    expect(august).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByRole('region')).not.toBeInTheDocument()
  })

  it('says so when a month has no transactions', async () => {
    storeSettings({ categoryIds: ['div'], accountIds: [], months: 12 })
    api.get.mockImplementation((url: string) =>
      Promise.resolve({
        data: url.endsWith('/transactions')
          ? { currency: 'USD', month: '2026-07', items: [], total: '0' }
          : report,
      }),
    )
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    renderWithProviders(<Tab />)

    await user.click(await screen.findByRole('button', { name: 'July 2026' }))

    expect(await screen.findByText(t('categoryMonths.noTransactions'))).toBeInTheDocument()
  })
})
