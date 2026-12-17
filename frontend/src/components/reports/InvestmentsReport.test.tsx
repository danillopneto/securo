import { beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, within } from '@testing-library/react'

import '@/components/stock-charts'
import { InvestmentsReport } from '@/components/reports/InvestmentsReport'
import { REPORTS, defaultLayout } from '@/lib/library'
import { renderWithProviders, t } from '@/test/utils'

const { client, collection } = vi.hoisted(() => ({
  client: { get: vi.fn() },
  collection: { activeWalletIds: null as string[] | null },
}))

vi.mock('@/lib/api', () => ({ default: client }))
vi.mock('@/hooks/use-display-locale', () => ({
  useDisplayLocale: () => 'en-US',
  useDateLocale: () => 'en-US',
}))
vi.mock('@/hooks/use-privacy-mode', () => ({ usePrivacyMode: () => ({ mask: (value: string) => value }) }))
vi.mock('@/contexts/collection-filter-context', () => ({ useCollectionFilter: () => collection }))

const holding = (name: string, asset_class: string, type: string, value: string, invested: string | null, over = {}) => ({
  asset_id: `${name}-${value}`, name, ticker: null, asset_class, type, group_id: 'inter', wallet_name: 'Inter',
  currency: 'BRL', invested, value, invested_primary: invested, value_primary: value,
  payouts: '0.00', payouts_primary: '0.00', ...over,
})
const answer = (positions: unknown[]) => client.get.mockResolvedValue({ data: { primary_currency: 'BRL', positions } })
const shares = () => screen.findByRole('table', { name: t('stockMarket.allocation') })
const rowsOf = (table: HTMLElement) => within(table).getAllByRole('rowheader').map((cell) => cell.textContent)

beforeEach(() => {
  vi.clearAllMocks()
  collection.activeWalletIds = null
  answer([
    holding('Treasury 2032', 'fixed_income', 'TREASURY', '600.00', '500.00'),
    holding('Treasury 2032', 'fixed_income', 'TREASURY', '100.00', '90.00', { wallet_name: 'XP', group_id: 'xp' }),
    holding('LCD BNDES', 'fixed_income', 'LCD', '100.00', '100.00'),
    holding('Suzano', 'stock', 'stock', '150.00', '200.00', { ticker: 'SUZB3.SA' }),
    holding('Box', 'reserve', 'reserve', '50.00', null),
  ])
})

describe('the investments report', () => {
  it('waits in the library instead of joining the default reports', () => {
    expect(REPORTS.map((entry) => entry.id)).toContain('investments')
    expect(defaultLayout('reports').map((item) => item.id)).not.toContain('investments')
  })

  it('opens by class, with a reserve in the value and not in the profit', async () => {
    renderWithProviders(<InvestmentsReport />)

    const table = await shares()
    expect(client.get).toHaveBeenCalledWith('/investments')
    expect(rowsOf(table)).toEqual([t('investments.classFixedIncome'), t('assets.typeStock'), t('investments.classReserve')])
    expect(within(table).getAllByRole('row')[1]).toHaveTextContent('R$800.00')
    expect(within(table).getAllByRole('row')[1]).toHaveTextContent('80.0%')

    const profit = screen.getByRole('list', { name: t('stockMarket.profitAndLoss') })
    expect(within(profit).getAllByRole('listitem')).toHaveLength(2)
    expect(profit).toHaveTextContent('R$110.00')
    expect(screen.getByText(t('investments.profitNote'))).toBeVisible()
  })

  it('adds what each one paid to the profit when asked', async () => {
    const first = renderWithProviders(<InvestmentsReport />)
    await shares()
    // Nothing recorded, nothing to choose.
    expect(screen.queryByRole('button', { name: t('stockMarket.withPayouts') })).not.toBeInTheDocument()
    first.unmount()

    answer([holding('Fund', 'reit', 'reit', '90.00', '100.00', { payouts: '30.00', payouts_primary: '30.00' })])
    const { user } = renderWithProviders(<InvestmentsReport />)
    await shares()
    const profit = screen.getByRole('list', { name: t('stockMarket.profitAndLoss') })
    expect(profit).toHaveTextContent('-R$10.00')
    await user.click(screen.getByRole('button', { name: t('stockMarket.withPayouts') }))
    expect(profit).toHaveTextContent('R$20.00')
    expect(screen.getByText(t('stockMarket.withPayoutsHint'))).toBeVisible()
    expect(screen.queryByText(t('investments.profitNote'))).not.toBeInTheDocument()
  })

  it('groups by type and asset, adding up one title held twice', async () => {
    const { user } = renderWithProviders(<InvestmentsReport />)
    const table = await shares()

    await user.click(screen.getByRole('button', { name: t('assets.type') }))
    expect(rowsOf(table)).toEqual([
      t('investments.typeTreasury'), t('assets.typeStock'), 'LCD', t('investments.classReserve'),
    ])
    await user.click(screen.getByRole('button', { name: t('assets.colAsset') }))
    expect(rowsOf(table)).toEqual(['Treasury 2032', 'SUZB3', 'LCD BNDES', 'Box'])
    expect(within(table).getAllByRole('row')[1]).toHaveTextContent('R$700.00')
  })

  it('filters by class', async () => {
    const { user } = renderWithProviders(<InvestmentsReport />)
    const table = await shares()

    await user.click(screen.getByRole('button', { name: t('stockMarket.filters') }))
    await user.click(await screen.findByRole('menuitem', { name: t('investments.colClass') }))
    await user.click(await screen.findByRole('menuitemcheckbox', { name: t('investments.classReserve') }))
    await user.keyboard('{Escape}')
    expect(rowsOf(table)).toEqual([t('investments.classReserve')])
  })

  it('follows the active collection', async () => {
    collection.activeWalletIds = ['xp']
    renderWithProviders(<InvestmentsReport />)
    expect(within(await shares()).getAllByRole('row')[1]).toHaveTextContent('R$100.00')
  })

  it('points to the assets page when empty, and offers to try again', async () => {
    answer([])
    const first = renderWithProviders(<InvestmentsReport />)
    expect(await screen.findByRole('link', { name: t('stockMarket.openAssets') })).toHaveAttribute('href', '/assets')
    first.unmount()

    client.get.mockRejectedValue(new Error('down'))
    const { user } = renderWithProviders(<InvestmentsReport />)
    const retry = await screen.findByRole('button', { name: t('common.retry') })
    answer([holding('Box', 'reserve', 'reserve', '50.00', null)])
    await user.click(retry)
    expect(await shares()).toBeVisible()
  })
})
