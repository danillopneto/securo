import { beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'

import StockMarketPage from '@/pages/stock-market'
import { renderWithProviders, t } from '@/test/utils'

const { client, api, filter, privacy, phone } = vi.hoisted(() => {
  const client = { get: vi.fn() }
  return {
    client,
    api: { assets: { transactions: vi.fn() } },
    filter: { activeWalletIds: null as string[] | null },
    privacy: { on: false },
    phone: { on: false },
  }
})

vi.mock('@/lib/api', () => ({ default: client, ...api }))
vi.mock('@/hooks/use-display-locale', () => ({
  useDisplayLocale: () => 'en-US',
  useDateLocale: () => 'en-US',
}))
vi.mock('@/hooks/use-media-query', () => ({ useMediaQuery: () => phone.on }))
vi.mock('@/hooks/use-privacy-mode', () => ({
  usePrivacyMode: () => ({ mask: (value: string) => (privacy.on ? '•••••' : value) }),
}))
vi.mock('@/contexts/collection-filter-context', () => ({ useCollectionFilter: () => filter }))

const SUZB3 = {
  asset_id: 'suzb', name: 'Suzano', ticker: 'SUZB3.SA', type: 'stock', logo_url: null,
  group_id: 'xp', wallet_name: 'XP', currency: 'BRL', units: '400', average_price: '50.38',
  price: '48.57', day_change_pct: '-2.37', price_date: '2026-12-15',
  quoted_at: '2026-12-15T19:38:00Z', is_saved_price: false, invested: '20152.00',
  value: '19428.00', profit: '-724.00', profit_pct: '-3.59', invested_primary: '20152.00',
  value_primary: '19428.00', value_usd: '3364.09',
}
const AAPL = {
  ...SUZB3, asset_id: 'aapl', name: 'Apple', ticker: 'AAPL', group_id: 'avenue', wallet_name: 'Avenue',
  currency: 'USD', units: '10', average_price: '150', price: '200', day_change_pct: '1.25',
  invested: '1500.00', value: '2000.00', profit: '500.00', profit_pct: '33.33',
  invested_primary: '8662.65', value_primary: '11550.20', value_usd: '2000.00',
}

const answer = (positions: unknown[], primary_currency = 'BRL') =>
  client.get.mockResolvedValue({ data: { primary_currency, positions } })
const rowOf = async (ticker: string) => (await screen.findByText(ticker)).closest('tr') as HTMLElement

beforeEach(() => {
  vi.clearAllMocks()
  filter.activeWalletIds = null
  privacy.on = false
  phone.on = false
  answer([SUZB3, AAPL])
})

describe('Stock market page', () => {
  it("shows each holding with its broker, today's change and the totals", async () => {
    renderWithProviders(<StockMarketPage />)

    const row = await rowOf('SUZB3')
    expect(client.get).toHaveBeenCalledWith('/stock-market')
    expect(within(row).getByText('XP')).toBeVisible()
    expect(within(row).getByText('-2.37%')).toBeVisible()
    expect(within(row).getByText('-3.59%')).toBeVisible()
    expect(within(await rowOf('AAPL')).getByText('+1.25%')).toBeVisible()

    const footer = screen.getByText(t('stockMarket.total')).closest('tr') as HTMLElement
    expect(footer).toHaveTextContent('R$30,978.20')
    expect(footer).toHaveTextContent('$5,364.09')
  })

  it('filters by type and broker, and adds up only what is left', async () => {
    const etf = { ...SUZB3, asset_id: 'hash', ticker: 'HASH11.SA', type: 'etf' }
    answer([SUZB3, etf, AAPL])
    const { user } = renderWithProviders(<StockMarketPage />)
    const footer = (await screen.findByText(t('stockMarket.total'))).closest('tr') as HTMLElement

    await user.click(screen.getByRole('button', { name: t('stockMarket.filters') }))
    // The menu names the filters first; each opens its own options.
    expect(screen.queryByRole('menuitemcheckbox')).not.toBeInTheDocument()
    await user.click(await screen.findByRole('menuitem', { name: t('assets.type') }))
    await user.click(await screen.findByRole('menuitemcheckbox', { name: t('assets.typeStock') }))
    expect(screen.queryByText('HASH11')).not.toBeInTheDocument()
    expect(footer).toHaveTextContent('R$30,978.20')

    // The options stay open for a second choice.
    await user.click(screen.getByRole('menuitemcheckbox', { name: t('assets.typeEtf') }))
    expect(screen.getByText('HASH11')).toBeInTheDocument()
    await user.click(screen.getByRole('menuitemcheckbox', { name: t('assets.typeEtf') }))
    // The filter says what it holds.
    expect(screen.getByRole('menuitem', { name: new RegExp(`${t('assets.type')}.*${t('assets.typeStock')}`) })).toBeVisible()
    await user.click(screen.getByRole('menuitem', { name: t('stockMarket.colWallet') }))
    await user.click(await screen.findByRole('menuitemcheckbox', { name: 'XP' }))
    await user.keyboard('{Escape}')
    expect(screen.queryByText('AAPL')).not.toBeInTheDocument()
    expect(footer).toHaveTextContent('R$19,428.00')
    expect(screen.getByRole('status')).toHaveTextContent(t('stockMarket.filteredCount', { shown: 1, total: 3 }))

    // A chip takes its own filter off and leaves the other.
    await user.click(screen.getByRole('button', { name: new RegExp(`^${t('assets.type')}:\\s*${t('assets.typeStock')}$`) }))
    expect(screen.getByText('HASH11')).toBeVisible()
    expect(screen.queryByText('AAPL')).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: t('transactions.clearFilters') }))
    expect(screen.getByText('AAPL')).toBeVisible()
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
  })

  it('opens the options in place of the menu on a phone', async () => {
    phone.on = true
    const { user } = renderWithProviders(<StockMarketPage />)
    await rowOf('SUZB3')

    await user.click(screen.getByRole('button', { name: t('stockMarket.filters') }))
    await user.click(await screen.findByRole('menuitem', { name: t('stockMarket.colWallet') }))
    expect(screen.queryByRole('menuitem', { name: t('assets.currency') })).not.toBeInTheDocument()
    await user.click(screen.getByRole('menuitemcheckbox', { name: 'Avenue' }))
    expect(screen.queryByText('SUZB3')).not.toBeInTheDocument()

    await user.click(screen.getByRole('menuitem', { name: t('transactions.filtersBar.clearSelection') }))
    expect(screen.getByText('SUZB3')).toBeInTheDocument()
    await user.click(screen.getByRole('menuitem', { name: t('common.back') }))
    expect(screen.getByRole('menuitem', { name: t('assets.currency') })).toBeVisible()
  })

  it('finds a holding by its code or name', async () => {
    const { user } = renderWithProviders(<StockMarketPage />)
    await rowOf('SUZB3')
    const search = screen.getByRole('textbox', { name: t('stockMarket.searchPlaceholder') })

    await user.type(search, 'apple')
    expect(screen.getByText('AAPL')).toBeVisible()
    expect(screen.queryByText('SUZB3')).not.toBeInTheDocument()

    await user.clear(search)
    await user.type(search, 'nothing like it')
    expect(screen.getByText(t('stockMarket.noMatch'))).toBeVisible()
  })

  it('shows the profit of a foreign holding in the primary currency too', async () => {
    renderWithProviders(<StockMarketPage />)

    const row = await rowOf('AAPL')
    expect(within(row).getByText('$500.00')).toBeVisible()
    expect(within(row).getByText('R$2,887.55')).toBeVisible()
    expect(within(await rowOf('SUZB3')).getAllByText('-R$724.00')).toHaveLength(1)
  })

  it('marks an average price typed by the person', async () => {
    answer([{ ...SUZB3, average_price_entered: true }, AAPL])
    renderWithProviders(<StockMarketPage />)

    expect(within(await rowOf('SUZB3')).getByRole('img', { name: t('assets.avgPriceEntered') })).toBeVisible()
    expect(within(await rowOf('AAPL')).queryByRole('img')).not.toBeInTheDocument()
  })

  it('opens the purchases by date, each with its change since', async () => {
    api.assets.transactions.mockResolvedValue([{
      id: 't1', asset_id: 'suzb', kind: 'buy', quantity: 400, price: 50.38, fee: 0,
      date: '2025-07-09', source: 'manual', notes: null, old_units: null, new_units: null,
    }])
    const { user } = renderWithProviders(<StockMarketPage />)

    const toggle = await screen.findByRole('button', {
      name: t('stockMarket.showTransactions', { ticker: 'SUZB3' }),
    })
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    await user.click(toggle)

    const ledger = await screen.findByRole('table', { name: t('assets.ledgerTitle') })
    expect(api.assets.transactions).toHaveBeenCalledWith('suzb')
    expect(within(ledger).getByText('7/9/2025')).toBeVisible()
    expect(within(ledger).getByText('-3.59%')).toBeVisible()
    expect(toggle).toHaveAttribute('aria-expanded', 'true')

    await user.click(toggle)
    expect(screen.queryByRole('table', { name: t('assets.ledgerTitle') })).not.toBeInTheDocument()
  })

  it('sorts by a column and returns to the original order', async () => {
    const { user } = renderWithProviders(<StockMarketPage />)
    await rowOf('SUZB3')
    const order = () => screen.getAllByText(/^(SUZB3|AAPL)$/).map((el) => el.textContent)
    const header = screen.getByRole('button', { name: t('stockMarket.colDayChange') })

    await user.click(header)
    expect(order()).toEqual(['AAPL', 'SUZB3'])
    expect(header.closest('th')).toHaveAttribute('aria-sort', 'descending')
    await user.click(header)
    await user.click(header)
    expect(order()).toEqual(['SUZB3', 'AAPL'])
  })

  it('marks a saved price when there is no quote', async () => {
    answer([{ ...SUZB3, is_saved_price: true, day_change_pct: null }])
    renderWithProviders(<StockMarketPage />)

    expect(within(await rowOf('SUZB3')).getByText(t('stockMarket.savedPrice'))).toBeVisible()
  })

  it("follows the active collection's wallets", async () => {
    filter.activeWalletIds = ['avenue']
    renderWithProviders(<StockMarketPage />)

    await rowOf('AAPL')
    expect(screen.queryByText('SUZB3')).not.toBeInTheDocument()
  })

  it('hides amounts in privacy mode but keeps the percentages', async () => {
    privacy.on = true
    renderWithProviders(<StockMarketPage />)

    const row = await rowOf('SUZB3')
    expect(row).not.toHaveTextContent('19,428')
    expect(row).toHaveTextContent('-2.37%')
  })

  it('drops the dollar column in a workspace kept in dollars', async () => {
    answer([AAPL], 'USD')
    renderWithProviders(<StockMarketPage />)

    await rowOf('AAPL')
    expect(screen.queryByRole('button', { name: t('stockMarket.colUsd') })).not.toBeInTheDocument()
  })

  it('points to the assets page when there is nothing to show', async () => {
    answer([])
    renderWithProviders(<StockMarketPage />)

    expect(await screen.findByText(t('stockMarket.empty'))).toBeVisible()
    expect(screen.getByRole('link', { name: t('stockMarket.openAssets') })).toHaveAttribute('href', '/assets')
  })

  it('offers to try again when it cannot load', async () => {
    client.get.mockRejectedValue(new Error('down'))
    const { user } = renderWithProviders(<StockMarketPage />)

    const retry = await screen.findByRole('button', { name: t('common.retry') })
    answer([SUZB3])
    await user.click(retry)
    await waitFor(async () => expect(await rowOf('SUZB3')).toBeVisible())
  })
})
