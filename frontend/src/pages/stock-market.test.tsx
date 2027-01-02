import { beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'

// The page loads it on demand; loaded here, the first test does not wait for it.
import '@/components/stock-charts'
import '@/components/symbol-chart'
import { localDateString } from '@/lib/date-utils'
import StockMarketPage from '@/pages/stock-market'
import { renderWithProviders, t } from '@/test/utils'

const { client, api, filter, privacy, phone } = vi.hoisted(() => {
  const client = { get: vi.fn() }
  return {
    client,
    api: { assets: { transactions: vi.fn() }, info: { get: vi.fn() } },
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
  price: '48.57', day_change_pct: '-2.37', day_change: '-472.00', day_change_primary: '-472.00',
  price_date: '2026-12-15',
  quoted_at: '2026-12-15T19:38:00Z', is_saved_price: false, invested: '20152.00',
  value: '19428.00', profit: '-724.00', profit_pct: '-3.59', invested_primary: '20152.00',
  value_primary: '19428.00', value_usd: '3364.09',
  payouts: '0.00', payouts_primary: '0.00',
}
const AAPL = {
  ...SUZB3, asset_id: 'aapl', name: 'Apple', ticker: 'AAPL', group_id: 'avenue', wallet_name: 'Avenue',
  currency: 'USD', units: '10', average_price: '150', price: '200', day_change_pct: '1.25',
  day_change: '24.69', day_change_primary: '142.59',
  invested: '1500.00', value: '2000.00', profit: '500.00', profit_pct: '33.33',
  invested_primary: '8662.65', value_primary: '11550.20', value_usd: '2000.00',
}

const NO_DAY = { symbol: '', day: null, previous_close: null, points: [] }
const answer = (
  positions: unknown[], primary_currency = 'BRL',
  market: unknown[] = [], intraday: unknown = NO_DAY,
  { bonds = [], history = {} }: { bonds?: unknown[]; history?: Record<string, unknown> } = {},
) => client.get.mockImplementation(async (url: string, config?: { params?: { range?: string } }) => ({
  data: url === '/stock-market/market' ? { items: market }
    : url === '/stock-market/intraday' ? intraday
      : url === '/stock-market/treasury' ? { bonds }
        : url === '/stock-market/history' ? history[config?.params?.range ?? ''] ?? { points: [] }
      : { primary_currency, positions },
}))
const item = (
  key: string, kind: 'index' | 'currency', price: string, day: string,
  ytd: string | null = null, currency: string | null = null,
) => ({
  key, kind, symbol: key.toUpperCase(), currency, price, day_change_pct: day, ytd_pct: ytd,
  price_date: '2026-12-15', quoted_at: null,
})
const MARKET = [
  item('ibovespa', 'index', '165999.55', '0.57', '2.44'),
  item('ifix', 'index', '3511.17', '1.22', '-8.12'),
  item('sp500', 'index', '7343.58', '0.58', '6.66'),
  item('nasdaq', 'index', '24888.18', '1.92', '7.08'),
  item('usd', 'currency', '5.6795', '0.28', '3.27', 'BRL'),
  item('btc', 'currency', '46111.33', '-1.99', '-47.31', 'USD'),
]
const rowOf = async (ticker: string) => (await screen.findByText(ticker)).closest('tr') as HTMLElement

beforeEach(() => {
  vi.clearAllMocks()
  api.info.get.mockResolvedValue({ features: { performance_benchmarks: true } })
  // Recharts keeps the last text it measured in a span of its own on the body.
  document.getElementById('recharts_measurement_span')?.remove()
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
    expect(within(row).getAllByText('-3.59%')[0]).toBeVisible()
    expect(within(await rowOf('AAPL')).getByText('+1.25%')).toBeVisible()

    const footer = screen.getByText(t('stockMarket.total')).closest('tr') as HTMLElement
    expect(footer).toHaveTextContent('R$30,978.20')
    expect(footer).toHaveTextContent('$5,364.09')
  })

  it('shows the type beside the ticker and the profit percentage in its own column', async () => {
    renderWithProviders(<StockMarketPage />)
    const row = await rowOf('SUZB3')

    expect(screen.queryByRole('columnheader', { name: t('assets.type') })).not.toBeInTheDocument()
    expect(within(row).getByText(t('assets.typeStock')).closest('td')).toBe(within(row).getByText('SUZB3').closest('td'))

    const header = screen.getByRole('columnheader', { name: t('stockMarket.colProfitPct') })
    const column = (header as HTMLTableCellElement).cellIndex
    expect(row.children[column]).toHaveTextContent(/^-3\.59%$/)
    // Said once: the amount beside it no longer repeats it.
    expect(row.children[column - 1]).toHaveTextContent(/^-R\$724\.00$/)

    // The total's first cell spans several columns, and its figures still sit under their headers.
    const footer = screen.getByText(t('stockMarket.total')).closest('tr') as HTMLTableRowElement
    const cells = [...footer.cells]
    expect(cells.reduce((sum, cell) => sum + cell.colSpan, 0)).toBe(screen.getAllByRole('columnheader').length)
    expect(cells[column - cells[0].colSpan + 1]).toHaveTextContent(/^\+7\.51%$/)

  })

  it('shows the wallet under the quantity, and the full name of a long one in a hint', async () => {
    const long = 'Conta de investimentos da família'
    answer([SUZB3, { ...AAPL, wallet_name: long }, { ...SUZB3, asset_id: 'loose', ticker: 'VALE3.SA', wallet_name: null }])
    const { user } = renderWithProviders(<StockMarketPage />)
    const quantity = async (ticker: string) => within(await rowOf(ticker)).getAllByRole('cell')[1]

    expect(screen.queryByRole('columnheader', { name: t('assets.wallet') })).not.toBeInTheDocument()
    // Named for a screen reader, now that no header says it.
    expect(await quantity('SUZB3')).toHaveTextContent(`400${t('assets.wallet')}:XP`)
    expect(await quantity('VALE3')).toHaveTextContent(/^400$/)

    await user.hover(within(await quantity('AAPL')).getByText(long))
    expect(await screen.findByRole('tooltip')).toHaveTextContent(long)
  })

  it("opens with today's highest change first, and can go back to the order of the assets page", async () => {
    const steady = { ...SUZB3, asset_id: 'bova', ticker: 'BOVA11.SA', day_change_pct: '0.50' }
    answer([steady, SUZB3, AAPL])
    const { user } = renderWithProviders(<StockMarketPage />)
    await rowOf('SUZB3')

    const tickers = () => screen.getAllByText(/^(SUZB3|AAPL|BOVA11)$/).map((el) => el.textContent)
    const header = screen.getByRole('columnheader', { name: t('stockMarket.colDayChange') })
    expect(header).toHaveAttribute('aria-sort', 'descending')
    expect(tickers()).toEqual(['AAPL', 'BOVA11', 'SUZB3'])

    await user.click(within(header).getByRole('button'))
    expect(header).toHaveAttribute('aria-sort', 'ascending')
    expect(tickers()).toEqual(['SUZB3', 'BOVA11', 'AAPL'])

    await user.click(within(header).getByRole('button'))
    expect(header).toHaveAttribute('aria-sort', 'none')
    expect(tickers()).toEqual(['BOVA11', 'SUZB3', 'AAPL'])
  })

  it("shows today's result under the change and in a card", async () => {
    renderWithProviders(<StockMarketPage />)

    const row = await rowOf('SUZB3')
    expect(within(row).getByText('-2.37%').closest('td')).toHaveTextContent('-R$472.00')
    // Each holding's result in its own currency.
    expect(within(await rowOf('AAPL')).getByText('+1.25%').closest('td')).toHaveTextContent('$24.69')

    // The quotes are from an earlier day than today, so the card names it.
    const card = screen.getByRole('region', { name: /^Result of / })
    expect(card).toHaveTextContent('-R$329.41')
    expect(card).toHaveTextContent(t('stockMarket.dayUpDown', { up: 1, down: 1 }))

    const footer = screen.getByText(t('stockMarket.total')).closest('tr') as HTMLElement
    expect(footer).toHaveTextContent('-R$329.41')
  })

  it("shows the week's, the month's and the year's result, and what has no starting price", async () => {
    answer([
      { ...SUZB3, week_change_primary: '100.00', month_change_primary: '-50.00' },
      { ...AAPL, week_change_primary: '20.00' },
    ])
    renderWithProviders(<StockMarketPage />)
    await rowOf('SUZB3')

    const week = screen.getByRole('region', { name: t('stockMarket.weekResult') })
    expect(week).toHaveTextContent('R$120.00')
    expect(week).toHaveTextContent(t('stockMarket.dayUpDown', { up: 2, down: 0 }))
    expect(week).not.toHaveTextContent('No starting price')
    const month = screen.getByRole('region', { name: t('stockMarket.monthResult') })
    expect(month).toHaveTextContent('-R$50.00')
    expect(month).toHaveTextContent(t('stockMarket.missingStartPrice', { n: 1 }))
    // Nothing to add up for the year, so no card.
    expect(screen.queryByRole('region', { name: t('stockMarket.yearResult') })).not.toBeInTheDocument()
  })

  it('shows what was paid in the period and the result with it, only where something was', async () => {
    answer([{
      ...SUZB3, week_change_primary: '-20.00', week_payouts_primary: '0.00',
      month_change_primary: '-572.00', month_payouts_primary: '172.00',
    }])
    const { user } = renderWithProviders(<StockMarketPage />)
    await rowOf('SUZB3')

    const card = (period: string) => screen.getByRole('region', { name: t(`stockMarket.${period}Result`) })
    expect(card('month')).toHaveTextContent('-R$572.00')
    // 400 down on the 20,000 it was worth.
    expect(card('month')).toHaveTextContent(`${t('nav.payouts')}R$172.00-R$400.00-2.00%`)
    expect(card('week')).toHaveTextContent('-R$20.00')
    // Neither the week nor the day has the line.
    expect(screen.getAllByText(t('nav.payouts'))).toHaveLength(1)

    await user.hover(within(card('month')).getByText('-R$400.00'))
    expect(await screen.findByRole('tooltip'))
      .toHaveTextContent(t('stockMarket.periodPayoutsHint', { paid: 'R$172.00', result: '-R$400.00' }))
  })

  it("adds only the latest session to the day's result and says how many are out", async () => {
    answer([
      { ...SUZB3, day_change_pct: '0.00', day_change: '0.00', day_change_primary: '0.00', outside_session: true },
      { ...AAPL, price_date: '2026-12-16' },
    ])
    renderWithProviders(<StockMarketPage />)
    const note = await screen.findByText(t('stockMarket.outsideSession', { n: 1 }))
    const card = note.closest('section')!
    expect(card).toHaveTextContent('142.59')
    expect(card).toHaveTextContent(t('stockMarket.dayUpDown', { up: 1, down: 0 }))
    const total = screen.getByText(t('stockMarket.total')).closest('tr')!
    expect(total).toHaveTextContent('142.59')
  })

  describe('on a day with no trading', () => {
    const b3 = { ...SUZB3, exchange: 'b3' }
    const us = { ...AAPL, exchange: 'new_york' }
    const closed = (exchange: string, next_session: string) => ({ exchange, is_open: false, next_session })
    const open = (exchange: string) => ({ exchange, is_open: true, next_session: null })
    const show = async (positions: unknown[], exchanges: unknown[]) => {
      client.get.mockImplementation(async (url: string) => ({
        data: url === '/stock-market' ? { primary_currency: 'BRL', positions, exchanges } : { items: [] },
      }))
      renderWithProviders(<StockMarketPage />)
      await screen.findByText(t('stockMarket.total'))
      return screen.queryByRole('status')
    }

    it('says which exchange is closed, when it is back and that the other trades', async () => {
      const notice = await show([b3, us], [closed('b3', '2027-01-04'), open('new_york')])
      expect(notice).toHaveTextContent('B3 is closed today, back Monday, 01/04. New York is trading as usual.')
      expect(within(notice!).getByText('B3 is closed today')).toHaveClass('font-medium')
      expect(within(notice!).getByText('New York is trading as usual.')).toHaveClass('font-medium')
    })

    it('puts both in one sentence only when they are back on the same day', async () => {
      const notice = await show([b3, us], [closed('b3', '2027-01-04'), closed('new_york', '2027-01-04')])
      expect(notice).toHaveTextContent(/^B3 and New York are closed today, back Monday, 01\/04\.$/)
    })

    it('gives each its own day when they differ', async () => {
      const notice = await show([b3, us], [closed('b3', '2027-02-10'), closed('new_york', '2027-02-08')])
      expect(notice).toHaveTextContent(
        'B3 is closed today, back Wednesday, 02/10. New York is closed today, back Monday, 02/08.',
      )
    })

    it('says nothing when all of them trade', async () => {
      expect(await show([b3, us], [open('b3'), open('new_york')])).not.toBeInTheDocument()
    })

    const today = (code: string) => within(screen.getByText(code).closest('tr')!).getAllByRole('cell')[3]
    const total = () => within(screen.getByText(t('stockMarket.total')).closest('tr')!).getAllByRole('cell')[1]

    it('shows each holding at 0% and closed, and keeps the last session on the card', async () => {
      await show([b3, us], [closed('b3', '2027-01-04'), closed('new_york', '2027-01-04')])
      expect(today('SUZB3')).toHaveTextContent(/^0\.00%closed$/)
      expect(today('AAPL')).toHaveTextContent(/^0\.00%closed$/)
      expect(total()).toHaveTextContent(/^0\.00%R\$0\.00$/)
      expect(screen.getByRole('region', { name: /12\/15/ })).toHaveTextContent('-R$329.41')
      // Both at 0%: in the order of their last session.
      expect(today('AAPL').closest('tr')!.compareDocumentPosition(today('SUZB3').closest('tr')!))
        .toBe(Node.DOCUMENT_POSITION_FOLLOWING)
    })

    it('counts only what traded today when one of them is closed', async () => {
      const now = { ...us, price_date: localDateString() }
      await show([b3, now], [closed('b3', '2027-01-04'), open('new_york')])
      expect(today('SUZB3')).toHaveTextContent(/^0\.00%closed$/)
      expect(today('AAPL')).toHaveTextContent('+1.25%$24.69')
      expect(total()).toHaveTextContent('R$142.59')
    })

    it('is at 0%, not closed, before the first price of a trading day', async () => {
      await show([b3], [open('b3')])
      expect(today('SUZB3')).toHaveTextContent(/^0\.00%R\$0\.00$/)
    })

    it('leaves out an exchange the active collection has nothing on', async () => {
      filter.activeWalletIds = ['avenue']
      expect(await show([b3, us], [closed('b3', '2027-01-04'), open('new_york')])).not.toBeInTheDocument()
    })
  })

  it('leaves the indices to the market tab', async () => {
    answer([SUZB3, AAPL], 'BRL', MARKET)
    renderWithProviders(<StockMarketPage />)
    await rowOf('SUZB3')
    await waitFor(() => expect(client.get).toHaveBeenCalledWith('/stock-market/market'))

    expect(screen.queryByText('Ibovespa')).not.toBeInTheDocument()
  })

  it('lists indices and currencies on the market tab, and opens the day of one', async () => {
    answer([SUZB3], 'BRL', MARKET, {
      symbol: 'IBOVESPA', day: '2026-12-15', previous_close: '165000.00',
      points: [{ at: '2026-12-15T13:00:00Z', price: '165100.00' }, { at: '2026-12-15T13:05:00Z', price: '165999.55' }],
    })
    const { user } = renderWithProviders(<StockMarketPage />)
    await user.click(await screen.findByRole('tab', { name: t('stockMarket.marketTab') }))

    const indices = await screen.findByRole('table', { name: t('stockMarket.indices') })
    const nasdaq = within(indices).getByRole('row', { name: /NASDAQ/ })
    expect(nasdaq).toHaveTextContent('24,888.18')
    expect(nasdaq).toHaveTextContent('+7.08%')
    const currencies = screen.getByRole('table', { name: t('stockMarket.currencies') })
    expect(within(currencies).getByRole('row', { name: /Dollar/ })).toHaveTextContent('R$5.6795')
    expect(within(currencies).getByRole('row', { name: /Bitcoin/ })).toHaveTextContent('$46,111.33')

    await user.click(within(indices).getByRole('button', { name: t('stockMarket.showIntraday', { name: 'Ibovespa' }) }))
    expect(await screen.findByText(t('stockMarket.previousClose', { price: '165,000.00' }))).toBeVisible()
    expect(client.get).toHaveBeenCalledWith('/stock-market/intraday', { params: { symbol: 'IBOVESPA' } })
  })

  it('has no indices or market tab when the server turns market indices off', async () => {
    api.info.get.mockResolvedValue({ features: { performance_benchmarks: false } })
    answer([SUZB3], 'BRL', MARKET)
    renderWithProviders(<StockMarketPage />)
    await rowOf('SUZB3')
    await waitFor(() => expect(api.info.get).toHaveBeenCalled())

    expect(screen.queryByRole('tab', { name: t('stockMarket.marketTab') })).not.toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'Ibovespa' })).not.toBeInTheDocument()
    // A server with the switch off is not even asked.
    expect(client.get).not.toHaveBeenCalledWith('/stock-market/market')
  })

  it("draws a holding's day when its row opens", async () => {
    api.assets.transactions.mockResolvedValue([])
    answer([SUZB3], 'BRL', [], {
      symbol: 'SUZB3.SA', day: '2026-12-15', previous_close: '49.75',
      points: [{ at: '2026-12-15T13:00:00Z', price: '49.00' }, { at: '2026-12-15T13:05:00Z', price: '48.57' }],
    })
    const { user } = renderWithProviders(<StockMarketPage />)
    const row = await rowOf('SUZB3')
    await user.click(within(row).getByRole('button', { name: t('stockMarket.showTransactions', { ticker: 'SUZB3' }) }))

    expect(await screen.findByText(t('stockMarket.previousClose', { price: 'R$49.75' }))).toBeVisible()
    expect(client.get).toHaveBeenCalledWith('/stock-market/intraday', { params: { symbol: 'SUZB3.SA' } })
    // The price in the colour of its move, and the move in money after the percentage.
    const move = screen.getByText(/R\$48\.57 -2\.37% -R\$1\.18/)
    expect(move).toHaveClass('text-rose-700')
  })

  it('draws a longer period when it is chosen, measured from its start', async () => {
    api.assets.transactions.mockResolvedValue([])
    answer([SUZB3], 'BRL', [], NO_DAY, {
      history: {
        ytd: {
          symbol: 'SUZB3.SA', range: 'ytd', step: '1d', baseline: '40.00', baseline_on: '2025-12-30',
          points: [{ at: '2026-01-02T12:00:00Z', price: '41.00' }, { at: '2026-12-15T12:00:00Z', price: '48.00' }],
        },
      },
    })
    const { user } = renderWithProviders(<StockMarketPage />)
    const row = await rowOf('SUZB3')
    await user.click(within(row).getByRole('button', { name: t('stockMarket.showTransactions', { ticker: 'SUZB3' }) }))

    const periods = await screen.findByRole('group', { name: t('stockMarket.chartPeriod', { name: 'SUZB3.SA' }) })
    expect(within(periods).getAllByRole('button').map((button) => button.textContent)).toEqual([
      '1D', '5D', '1M', '6M', 'YTD', '1Y', '5Y', 'Max',
    ])
    expect(within(periods).getByRole('button', { name: '1D' })).toHaveAttribute('aria-pressed', 'true')
    // Nothing longer is asked until it is chosen.
    expect(client.get).not.toHaveBeenCalledWith('/stock-market/history', expect.anything())

    await user.click(within(periods).getByRole('button', { name: 'YTD' }))
    expect(within(periods).getByRole('button', { name: 'YTD' })).toHaveAttribute('aria-pressed', 'true')
    // Against the close of the year before, not the year's first one.
    expect(await screen.findByText(t('stockMarket.since', { date: 'Dec 30, 2025' }))).toBeVisible()
    expect(screen.getByText(/R\$48\.00 \+20\.00% \+R\$8\.00/)).toHaveClass('text-emerald-700')
    expect(client.get).toHaveBeenCalledWith('/stock-market/history', { params: { symbol: 'SUZB3.SA', range: 'ytd' } })

    await user.click(within(periods).getByRole('button', { name: '5Y' }))
    expect(await screen.findByText(t('stockMarket.noHistory'))).toBeVisible()
  })

  const BONDS = [
    {
      symbol: 'TD:SELIC:2031-03-01', name: 'Tesouro Selic 2031', maturity: '2031-03-01', indexer: 'SELIC',
      rate: '0.107', day_change: '0.00', ytd_change: '0.01', price: '20482.63', priced_at: '2026-12-22T12:19:43Z',
    },
    {
      symbol: 'TD:PRE:2029-01-01', name: 'Tesouro Prefixado 2029', maturity: '2029-01-01', indexer: null,
      rate: '13.55', day_change: '-0.04', ytd_change: '0.75', price: '775.18', priced_at: '2026-12-22T12:19:43Z',
    },
    {
      symbol: 'TD:IPCA:2040-08-15', name: 'Tesouro IPCA+ 2040', maturity: '2040-08-15', indexer: 'IPCA',
      rate: '7.22', day_change: null, ytd_change: null, price: '1864.04', priced_at: '2026-12-22T12:19:43Z',
    },
  ]
  const openMarket = async () => {
    const { user } = renderWithProviders(<StockMarketPage />)
    await user.click(await screen.findByRole('tab', { name: t('stockMarket.marketTab') }))
    await screen.findByRole('table', { name: t('stockMarket.indices') })
    return user
  }

  it('lists the Treasury bonds on sale, and opens the rate of one over a period', async () => {
    answer([SUZB3], 'BRL', MARKET, NO_DAY, {
      bonds: BONDS,
      history: {
        '1m': {
          symbol: 'TD:PRE:2029-01-01', range: '1m', step: '1d', baseline: '15.37', baseline_on: '2026-11-23',
          points: [{ at: '2026-11-23T12:00:00Z', price: '15.37' }, { at: '2026-12-22T12:00:00Z', price: '13.55' }],
        },
      },
    })
    const user = await openMarket()

    const table = await screen.findByRole('table', { name: t('stockMarket.treasury') })
    expect(within(table).getByRole('row', { name: /Selic 2031/ })).toHaveTextContent('SELIC + 0.107%')
    expect(within(table).getByRole('row', { name: /IPCA\+ 2040/ })).toHaveTextContent('IPCA + 7.22%——')
    const fixed = within(table).getByRole('row', { name: /Prefixado 2029/ })
    expect(fixed).toHaveTextContent('13.55%-0.04 p.p.+0.75 p.p.R$775.181/1/2029')

    await user.click(within(fixed).getByRole('button', { name: t('stockMarket.showRates', { name: 'Tesouro Prefixado 2029' }) }))
    // One rate a day: there is no day to draw.
    const periods = await screen.findByRole('group', { name: t('stockMarket.chartPeriod', { name: 'Tesouro Prefixado 2029' }) })
    expect(within(periods).queryByRole('button', { name: '1D' })).not.toBeInTheDocument()
    // In points, and not in the colours of gain and loss.
    const move = await screen.findByText('13.55% -1.82 p.p.')
    expect(move).toHaveClass('text-orange-700')
  })

  it('shows where each change is heading, and a rate in blue and orange', async () => {
    answer([SUZB3], 'BRL', MARKET, NO_DAY, { bonds: BONDS })
    await openMarket()

    const rows = within(screen.getByRole('table', { name: t('stockMarket.indices') })).getAllByRole('row').slice(1)
    const badges = rows.flatMap((row) => within(row).getAllByText(/^[+-]\d.*%$/))
    expect(badges.length).toBeGreaterThan(0)
    for (const badge of badges) {
      const up = badge.textContent?.startsWith('+')
      expect(badge.querySelector(up ? '.lucide-arrow-up' : '.lucide-arrow-down')).toBeInTheDocument()
      expect(badge).toHaveClass(up ? 'text-emerald-700' : 'text-rose-700')
    }

    const move = await screen.findByText('-0.04 p.p.')
    expect(move.querySelector('.lucide-arrow-down')).toBeInTheDocument()
    expect(move).toHaveClass('text-orange-700')
    const year = screen.getByText('+0.75 p.p.')
    expect(year.querySelector('.lucide-arrow-up')).toBeInTheDocument()
    expect(year).toHaveClass('text-blue-700')
    // Nothing moved: no arrow and no colour.
    const still = screen.getByText('0.00 p.p.')
    expect(still.querySelector('svg')).not.toBeInTheDocument()
    expect(still).toHaveClass('text-foreground')
  })

  it('says so when the bonds could not be read', async () => {
    answer([SUZB3], 'BRL', MARKET)
    await openMarket()
    expect(await screen.findByText(t('stockMarket.treasuryUnavailable'))).toBeVisible()
  })

  it('has no Treasury bonds when the server has them off', async () => {
    api.info.get.mockResolvedValue({ features: { performance_benchmarks: true, tesouro_direto: false } })
    answer([SUZB3], 'BRL', MARKET, NO_DAY, { bonds: BONDS })
    await openMarket()
    expect(screen.queryByRole('table', { name: t('stockMarket.treasury') })).not.toBeInTheDocument()
    // A server with the switch off is not even asked.
    expect(client.get).not.toHaveBeenCalledWith('/stock-market/treasury')
  })

  it('asks no Treasury bond for who does not keep their money in reais', async () => {
    answer([AAPL], 'USD', MARKET, NO_DAY, { bonds: BONDS })
    await openMarket()
    expect(client.get).not.toHaveBeenCalledWith('/stock-market/treasury')
  })

  it('says the quotes are being fetched while the page loads', async () => {
    client.get.mockImplementation(() => new Promise(() => {}))
    renderWithProviders(<StockMarketPage />)

    expect(await screen.findByText(t('stockMarket.loadingQuotes'))).toBeVisible()
  })

  it('says what the market tab, the bonds and a chart are waiting for', async () => {
    answer([SUZB3], 'BRL', [item('sp500', 'index', '6000.00', '0.50')])
    const answered = client.get.getMockImplementation()!
    client.get.mockImplementation((url: string, config?: unknown) => (
      url === '/stock-market/treasury' || url === '/stock-market/intraday' ? new Promise(() => {}) : answered(url, config)
    ))
    const user = await openMarket()
    expect(await screen.findByText(t('stockMarket.loadingTreasury'))).toBeVisible()
    await user.click(await screen.findByRole('button', { name: t('stockMarket.showIntraday', { name: 'S&P 500' }) }))
    expect(await screen.findByText(t('common.loadingOnline'))).toBeVisible()
  })

  it('stops saying the market is loading once it has failed', async () => {
    answer([SUZB3])
    const answered = client.get.getMockImplementation()!
    client.get.mockImplementation((url: string, config?: unknown) => (
      url === '/stock-market/market' ? Promise.reject(new Error('down')) : answered(url, config)
    ))
    const { user } = renderWithProviders(<StockMarketPage />)
    await user.click(await screen.findByRole('tab', { name: t('stockMarket.marketTab') }))
    expect(await screen.findByRole('alert')).toHaveTextContent(t('stockMarket.loadError'))
    expect(screen.queryByText(t('stockMarket.loadingQuotes'))).not.toBeInTheDocument()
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
    await user.click(screen.getByRole('menuitem', { name: t('assets.wallet') }))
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

  const openCharts = async (user: ReturnType<typeof renderWithProviders>['user']) => {
    await user.click(await screen.findByRole('tab', { name: t('stockMarket.chartsTab') }))
    return screen.findByRole('table', { name: t('stockMarket.allocation') })
  }

  it("draws what each group added to today's result", async () => {
    answer([SUZB3, { ...AAPL, type: 'etf' }])
    const { user } = renderWithProviders(<StockMarketPage />)
    await openCharts(user)
    const day = screen.getByRole('list', { name: t('stockMarket.dayContribution') })
    expect(within(day).getAllByRole('listitem').map((row) => row.textContent)).toEqual([
      expect.stringContaining('R$142.59'), expect.stringContaining('-R$472.00'),
    ])
  })

  it('sets each part of the portfolio beside its index today', async () => {
    const reit = { ...SUZB3, asset_id: 'hglg', ticker: 'HGLG11.SA', type: 'reit', day_change: '100.00', value: '10100.00' }
    answer([SUZB3, reit, AAPL], 'BRL', MARKET)
    const { user } = renderWithProviders(<StockMarketPage />)
    await openCharts(user)

    const compare = await screen.findByRole('list', { name: t('stockMarket.vsIndices') })
    const rows = within(compare).getAllByRole('listitem')
    expect(rows.map((row) => row.textContent)).toEqual([
      // -472 on 19,900 at the previous close, against the Ibovespa's +0.57%.
      expect.stringMatching(/-2\.37%.*\+0\.57%.*2\.94 p\.p\. below the Ibovespa/),
      expect.stringMatching(/\+1\.00%.*\+1\.22%.*0\.22 p\.p\. below the IFIX/),
      expect.stringMatching(/\+1\.25%.*\+0\.58%.*0\.67 p\.p\. above the S&P 500/),
    ])
  })

  it('draws the value and the profit of what the filters leave', async () => {
    answer([SUZB3, { ...AAPL, type: 'etf' }])
    const { user } = renderWithProviders(<StockMarketPage />)
    const shares = await openCharts(user)
    const etf = within(shares).getByRole('row', { name: new RegExp(t('assets.typeEtf')) })
    expect(etf).toHaveTextContent('R$11,550.20')
    expect(etf).toHaveTextContent('37.3%')
    expect(etf).toHaveTextContent('30.1%')

    const profit = screen.getByRole('list', { name: t('stockMarket.profitAndLoss') })
    expect(within(profit).getAllByRole('listitem').map((row) => row.textContent)).toEqual([
      expect.stringContaining('R$2,887.55'), expect.stringContaining('-R$724.00'),
    ])
    await user.click(screen.getByRole('button', { name: '%' }))
    expect(profit).toHaveTextContent('+33.33%')

    // Only dollars left: the charts speak dollars. The choices survive the tab.
    await user.click(screen.getByRole('button', { name: t('assets.colAsset') }))
    await user.type(screen.getByPlaceholderText(t('stockMarket.searchPlaceholder')), 'apple')
    expect(within(shares).getAllByRole('row')).toHaveLength(2)
    expect(shares).toHaveTextContent('$2,000.00')
    expect(shares).toHaveTextContent('AAPL')
    await user.click(screen.getByRole('tab', { name: t('stockMarket.tableTab') }))
    expect(screen.getByText('AAPL')).toBeVisible()
    await openCharts(user)
    expect(screen.getByRole('button', { name: t('assets.colAsset') })).toHaveAttribute('aria-pressed', 'true')
  })

  it('hides the amounts of the charts in privacy mode and says when a cost is missing', async () => {
    privacy.on = true
    answer([SUZB3, { ...AAPL, average_price: null, invested: null, invested_primary: null, profit: null, profit_pct: null }])
    const { user } = renderWithProviders(<StockMarketPage />)
    const shares = await openCharts(user)
    expect(screen.getByText(t('stockMarket.partialTotal'))).toBeVisible()
    expect(shares).toHaveTextContent('•••••')
    expect(document.body.textContent).not.toMatch(/R\$\d/)
  })

  it('opens the options in place of the menu on a phone', async () => {
    phone.on = true
    const { user } = renderWithProviders(<StockMarketPage />)
    await rowOf('SUZB3')

    await user.click(screen.getByRole('button', { name: t('stockMarket.filters') }))
    await user.click(await screen.findByRole('menuitem', { name: t('assets.wallet') }))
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

  it('shows each holding in its own currency, another one converted under it, and dollars in the totals', async () => {
    renderWithProviders(<StockMarketPage />)

    const foreign = await rowOf('AAPL')
    for (const amounts of ['$1,500.00R$8,662.65', '$2,000.00R$11,550.20', '$500.00R$2,887.55+33.33%']) {
      expect(foreign).toHaveTextContent(amounts)
    }
    const local = await rowOf('SUZB3')
    expect(local).toHaveTextContent('R$20,152.00R$19,428.00-R$724.00-3.59%')
    expect(local.textContent).not.toMatch(/(^|[^R])\$/)
    const footer = screen.getByText(t('stockMarket.total')).closest('tr') as HTMLElement
    for (const amounts of ['R$28,814.65$4,989.46', 'R$30,978.20$5,364.09', 'R$2,163.55$374.63+7.51%']) {
      expect(footer).toHaveTextContent(amounts)
    }
  })

  it('adjusts the profit and the average price by what a holding paid', async () => {
    answer([
      { ...SUZB3, payouts: '1000.00', payouts_primary: '1000.00' },
      { ...AAPL, payouts: '20.00', payouts_primary: '100.00' },
      { ...SUZB3, asset_id: 'vale', ticker: 'VALE3.SA' },
    ])
    const { user } = renderWithProviders(<StockMarketPage />)

    const cells = async (ticker: string) =>
      within(await rowOf(ticker)).getAllByRole('cell').map((cell) => cell.textContent).filter((_, i) => i === 2 || i === 8)
    const price = (now: string, average: string, adjusted?: string) =>
      now + t('stockMarket.averageLine', { price: average })
        + (adjusted ? t('stockMarket.adjustedLine', { price: adjusted }) : '')
    const paid = (amount: string) => t('stockMarket.payoutsLine', { amount })
    expect(await cells('SUZB3')).toEqual([price('R$48.57', 'R$50.38', 'R$47.88'), `R$276.00+1.37%${paid('R$1,000.00')}`])
    // Converted at the rate of the day it was paid, not today's.
    expect(await cells('AAPL')).toEqual([price('$200.00', '$150.00', '$148.00'), `$520.00R$2,987.55+34.67%${paid('$20.00')}`])
    expect(await cells('VALE3')).toEqual([price('R$48.57', 'R$50.38'), '—'])
    const footer = screen.getByText(t('stockMarket.total')).closest('tr') as HTMLElement
    expect(footer).toHaveTextContent(`R$2,539.55$442.43+5.19%${paid('R$1,100.00')}`)

    await user.click(screen.getByRole('button', { name: t('stockMarket.withPayouts') }))
    expect(screen.getAllByText(/^(SUZB3|AAPL|VALE3)$/).map((el) => el.textContent)).toEqual(['AAPL', 'SUZB3', 'VALE3'])

    await openCharts(user)
    await user.click(screen.getByRole('button', { name: t('assets.colAsset') }))
    await user.click(screen.getByRole('button', { name: t('stockMarket.withPayouts') }))
    const profit = screen.getByRole('list', { name: t('stockMarket.profitAndLoss') })
    expect(within(profit).getAllByRole('listitem').map((row) => row.textContent)).toEqual([
      'AAPLR$2,987.55', 'SUZB3R$276.00', 'VALE3-R$724.00',
    ])
  })

  it('says how far a holding at a loss has to rise, and nothing for one in profit', async () => {
    renderWithProviders(<StockMarketPage />)

    expect(within(await rowOf('SUZB3')).getAllByRole('cell').at(-1)).toHaveTextContent('+3.73%')
    expect(within(await rowOf('AAPL')).getAllByRole('cell').at(-1)).toHaveTextContent('—')
    expect(screen.getByRole('button', { name: t('stockMarket.colUpside') })).toBeVisible()
  })

  it("shows the holding's own currency alone when there is no exchange rate", async () => {
    answer([{ ...AAPL, invested_primary: null, value_primary: null }])
    renderWithProviders(<StockMarketPage />)

    const row = await rowOf('AAPL')
    expect(row).toHaveTextContent(`$2,000.00${t('assets.noFxRate')}`)
    expect(row).not.toHaveTextContent('R$')
  })

  it('shows a typed average price like any other, since it is edited in Assets', async () => {
    answer([{ ...SUZB3, average_price_entered: true }])
    renderWithProviders(<StockMarketPage />)

    const row = await rowOf('SUZB3')
    expect(within(row).getByText(t('stockMarket.averageLine', { price: 'R$50.38' }))).toBeVisible()
    expect(within(row).queryByRole('img')).not.toBeInTheDocument()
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

  it('keeps the average price under the price, and says when there is none', async () => {
    answer([SUZB3, { ...AAPL, average_price: null }])
    renderWithProviders(<StockMarketPage />)

    const price = async (ticker: string) => within(await rowOf(ticker)).getAllByRole('cell')[2]
    expect(await price('SUZB3')).toHaveTextContent(`R$48.57${t('stockMarket.averageLine', { price: 'R$50.38' })}`)
    expect(await price('AAPL')).toHaveTextContent(`$200.00${t('stockMarket.averageLine', { price: '—' })}`)
  })

  it('sorts by a column and returns to the original order', async () => {
    const { user } = renderWithProviders(<StockMarketPage />)
    await rowOf('SUZB3')
    const order = () => screen.getAllByText(/^(SUZB3|AAPL)$/).map((el) => el.textContent)
    const header = screen.getByRole('button', { name: t('stockMarket.colValue') })

    await user.click(header)
    expect(order()).toEqual(['SUZB3', 'AAPL'])
    expect(header.closest('th')).toHaveAttribute('aria-sort', 'descending')
    await user.click(header)
    expect(order()).toEqual(['AAPL', 'SUZB3'])
    await user.click(header)
    expect(order()).toEqual(['SUZB3', 'AAPL'])
    expect(header.closest('th')).toHaveAttribute('aria-sort', 'none')
  })

  it('marks a saved price when there is no quote', async () => {
    answer([{ ...SUZB3, is_saved_price: true, day_change_pct: null }])
    renderWithProviders(<StockMarketPage />)

    expect(within(await rowOf('SUZB3')).getByText(t('stockMarket.savedPrice'))).toBeVisible()
  })

  it('marks a holding the bank withdrew without proof as at its last known value', async () => {
    answer([{ ...SUZB3, is_saved_price: true, unconfirmed_withdrawal: true, day_change_pct: null }])
    renderWithProviders(<StockMarketPage />)

    const row = within(await rowOf('SUZB3'))
    expect(row.getByText(t('assets.unconfirmedWithdrawal.badge'))).toBeVisible()
    expect(row.queryByText(t('stockMarket.savedPrice'))).not.toBeInTheDocument()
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

  it('writes dollars once in a workspace kept in dollars', async () => {
    answer([{ ...AAPL, invested_primary: '1500.00', value_primary: '2000.00' }], 'USD')
    renderWithProviders(<StockMarketPage />)

    expect(within(await rowOf('AAPL')).getAllByText('$2,000.00')).toHaveLength(1)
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
