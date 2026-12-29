import { beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'

import type { DashboardScope } from '@/components/dashboard-widgets'
import { MonthSheetDetail } from '@/components/month-sheet'
import { WorkspaceContext } from '@/contexts/workspace-context'
import { formatCurrency } from '@/lib/format'
import { renderWithProviders, t } from '@/test/utils'
import type { MonthSheet } from '@/types'

const api = vi.hoisted(() => ({ dashboard: { monthSheet: vi.fn() } }))
vi.mock('@/lib/api', () => api)
vi.mock('@/hooks/use-display-locale', () => ({ useDisplayLocale: () => 'en-US', useDateLocale: () => 'en-US' }))
vi.mock('@/hooks/use-privacy-mode', () => ({ usePrivacyMode: () => ({ mask: (v: string) => v, privacyMode: false, MASK: '••••' }) }))

const usd = (value: number) => formatCurrency(value, 'USD', 'en-US')
const scope: DashboardScope = { month: '2026-11', activeAccountIds: null, activeWalletIds: null, noAccounts: false, currency: 'USD' }
const empty = { rows: [], total: '0' }

function sheet(overrides: Partial<MonthSheet> = {}): MonthSheet {
  return {
    month: '2026-11-01', today: '2026-11-20', currency: 'USD',
    income: empty, fixed: empty, cards: empty, variable: empty,
    opening_balance: '5000.00', result: '0', outside: '-2050.00',
    outside_items: [
      { name: 'CDB', category: 'Investments', date: '2026-11-15', amount: '-3000.00', investment: true },
      { name: 'LCA matured', category: 'Investments', date: '2026-11-16', amount: '1000.00', investment: true },
      { name: 'To a friend', category: 'Transfers', date: '2026-11-17', amount: '-80.00', investment: false },
      { name: null, category: null, date: null, amount: '30.00', investment: false },
    ],
    outside_ahead: [
      { name: 'Treasury', category: 'Investments', date: '2026-11-25', amount: '-200.00', investment: true },
      { name: 'Loan payment', category: 'Loan', date: '2026-11-26', amount: '-10.00', investment: false },
    ],
    days: [
      { date: '2026-11-15', balance: '2000.00' }, { date: '2026-11-16', balance: '3000.00' },
      { date: '2026-11-17', balance: '2950.00' },
    ],
    balance: '2950.00', expected_balance: '2740.00', ...overrides,
  }
}

function open(data: MonthSheet) {
  api.dashboard.monthSheet.mockResolvedValue(data)
  return renderWithProviders(
    <WorkspaceContext.Provider value={{ canWrite: true } as never}>
      <MonthSheetDetail scope={scope} spending={null} savings={null} netWorth={null} accrual={false} onAccrualChange={vi.fn()} />
    </WorkspaceContext.Provider>,
  )
}

const investments = () => screen.findByRole('button', { name: new RegExp(`^${t('reports.investments')}`) })
const names = () => screen.getAllByRole('listitem').map((item) => item.textContent)

beforeEach(() => vi.clearAllMocks())

describe('the investments group', () => {
  it('adds up what went in and out, and takes it off the other movements', async () => {
    open(sheet())

    expect(await investments()).toHaveTextContent(usd(-2200))
    expect(screen.getByRole('button', { name: new RegExp(`^${t('widgets.monthSheet.outside')}`) })).toHaveTextContent(usd(-60))
  })

  it('narrows both lists to the investments', async () => {
    open(sheet())
    await userEvent.click(await investments())

    expect(names()).toHaveLength(3)
    for (const name of ['Treasury', 'LCA matured', 'CDB']) expect(names().some((text) => text!.includes(name))).toBe(true)
  })

  it('is named in the chart on the day it moved the balance most', async () => {
    open(sheet())

    const chart = await screen.findByRole('img', { name: /^Balance day by day/ })
    expect(within(chart).getByText(new RegExp(t('reports.investments')))).toBeInTheDocument()
  })

  it('is left out of a month without any, and leaves no empty group behind', async () => {
    const only = sheet().outside_items.filter((item) => item.investment)
    const { unmount } = open(sheet({ outside: '-2000.00', outside_items: only, outside_ahead: [] }))
    await investments()
    expect(screen.queryByRole('button', { name: new RegExp(`^${t('widgets.monthSheet.outside')}`) })).not.toBeInTheDocument()
    unmount()

    open(sheet({ outside: '-50.00', outside_items: sheet().outside_items.filter((item) => !item.investment), outside_ahead: [] }))
    await screen.findByRole('button', { name: new RegExp(`^${t('widgets.monthSheet.outside')}`) })
    expect(screen.queryByRole('button', { name: new RegExp(`^${t('reports.investments')}`) })).not.toBeInTheDocument()
  })
})
