import { beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'

// Loaded on demand by the tab; loaded here, the first test does not wait for it.
import '@/components/payout-income-charts'
import { PayoutAssets } from '@/components/payout-assets'
import { NO_PAYOUT_FILTER, type Payout, type PayoutFilter } from '@/lib/payouts'
import { investmentClassName } from '@/lib/investments'
import { currentMonth, monthLabel, shiftMonth } from '@/lib/month-utils'
import { renderWithProviders, t } from '@/test/utils'

const { client } = vi.hoisted(() => ({ client: { get: vi.fn() } }))
vi.mock('@/lib/api', () => ({ default: client }))
vi.mock('@/hooks/use-display-locale', () => ({ useDisplayLocale: () => 'en-US', useDateLocale: () => 'en-US' }))
vi.mock('@/hooks/use-privacy-mode', () => ({ usePrivacyMode: () => ({ mask: (value: string) => value }) }))

const FUND = {
  asset_id: 'a1', user_id: 'ana', code: 'ABCD11', name: 'A FUND', asset_class: 'reit', currency: 'BRL', units: '1040',
  value_primary: '800.00', last_dividend: '0.095', last_ex_date: '2026-12-01', last_paid_on: '2026-12-14', is_monthly: true,
  monthly_income: '98.80', monthly_income_primary: '98.80', yield_on_cost_pct: '0.98', yield_pct: '1.13',
  yield_12m_pct: '12.00', received: '50.00', received_primary: '50.00', before_tax: false, payout_ids: [] as string[], received_partial: false,
}
const ETF = {
  ...FUND, asset_id: 'a2', user_id: 'bia', code: 'XYZ', name: 'AN ETF', asset_class: 'etf', currency: 'USD',
  value_primary: '800.00', last_paid_on: null, is_monthly: false, monthly_income: '2.00', monthly_income_primary: '10.00',
  yield_12m_pct: '4.00', received: '4.00', received_primary: '20.00',
}
const BOND = {
  ...FUND, asset_id: 'a3', code: 'CDB1', name: 'CDB1', asset_class: 'fixed_income', last_dividend: null,
  last_ex_date: null, last_paid_on: null, units: null, is_monthly: false, monthly_income: null, monthly_income_primary: null,
  yield_on_cost_pct: null, yield_pct: null, yield_12m_pct: null, before_tax: true,
}
const PEOPLE = [{ user_id: 'ana', name: 'Ana' }, { user_id: 'bia', name: 'Bia' }]

const PAYOUTS: Payout[] = Array.from({ length: 14 }, (_, i) => ({
  id: `p${i}`, user_id: 'ana', date: `2026-11-${30 - i}`, kind: 'yield', code: 'ABCD11', name: 'A FUND',
  asset_class: 'reit', asset_id: 'a1', is_held: true, amount: `${100 + i}.00`, tax: '0.00', before_tax: false,
  currency: 'BRL', amount_primary: `${100 + i}.00`, quantity: '1000', unit_amount: '0.1', institution: null,
  notes: null, source: 'b3',
}))

const onFilter = vi.fn()
const renderTab = (filter: Partial<PayoutFilter> = {}, payouts = PAYOUTS) =>
  renderWithProviders(<PayoutAssets payouts={payouts} collection={null} filter={{ ...NO_PAYOUT_FILTER, ...filter }} onFilter={onFilter} />)
const rowOf = async (code: string) => (await screen.findByRole('rowheader', { name: new RegExp(code) })).closest('tr') as HTMLElement
const codes = () => screen.getAllByRole('row').slice(1).map((row) => row.querySelector('th span')?.textContent)
const card = (label: string) => screen.getByText(label, { selector: 'dt' }).nextSibling
/** The month's income, in the middle of the donut. */
const donut = () => screen.getByText(t('payouts.perMonth'), { selector: 'span' }).nextSibling

beforeEach(() => {
  vi.clearAllMocks()
  client.get.mockResolvedValue({ data: { primary_currency: 'BRL', people: PEOPLE, items: [BOND, ETF, FUND] } })
})

describe('What each asset pays', () => {
  it('says it is fetching while the dividends are read', async () => {
    client.get.mockReturnValue(new Promise(() => {}))
    renderTab()
    expect(await screen.findByRole('status')).toHaveTextContent(t('common.loadingOnline'))
  })

  it('shows a unit dividend whole, and how the month was worked out', async () => {
    renderTab()
    const fund = await rowOf('ABCD11')
    expect(within(fund).getByText('R$0.095')).toBeVisible()
    expect(within(fund).getByText(t('payouts.exDate', { date: '12/1/2026' }))).toBeVisible()
    expect(within(fund).getByText(t('payouts.paidOn', { date: '12/14/2026' }))).toBeVisible()
    expect(within(fund).getByText('1.13%')).toBeVisible()
    expect(within(fund).queryByText(t('payouts.average12'))).not.toBeInTheDocument()
    const etf = await rowOf('XYZ')
    expect(within(etf).getByText(t('payouts.average12'))).toBeVisible()
    expect(within(etf).getByText('R$10.00')).toBeVisible()
    expect(within(etf).queryByText(t('payouts.paidOn', { date: '' }), { exact: false })).not.toBeInTheDocument()
    expect(within(etf).getByText('$2.00')).toBeVisible()
    expect(within(etf).getByText(/Bia/)).toBeVisible()
  })

  it('leaves what is not known as a dash, and marks interest before tax', async () => {
    renderTab()
    const bond = await rowOf('CDB1')
    expect(within(bond).getAllByText('—')).toHaveLength(5)
    // A bond announces no dividend, so nothing is missing from the totals.
    expect(screen.queryByText(t('payouts.assetsPartial'))).not.toBeInTheDocument()
    expect(within(bond).getByText(t('payouts.beforeTax'))).toBeVisible()
  })

  it('adds up what the filter leaves', async () => {
    const { unmount } = renderTab()
    await rowOf('XYZ')
    expect(donut()).toHaveTextContent('R$108.80')
    expect(card(t('payouts.yield12'))).toHaveTextContent('8.00%')
    unmount()
    // The history's kind does not reach this tab.
    renderTab({ person: ['bia'], kind: ['yield'] })
    await rowOf('XYZ')
    expect(codes()).toEqual(['XYZ'])
    expect(donut()).toHaveTextContent('R$10.00')
  })

  it("splits each column into its assets, in the donut's colours, and says what each brings", async () => {
    client.get.mockResolvedValue({ data: { primary_currency: 'BRL', people: PEOPLE, items: [
      ETF, { ...FUND, asset_id: 'a4', code: 'EFGH11', monthly_income_primary: '20.00' }, FUND,
    ] } })
    renderTab()
    const column = await screen.findByRole('button', { name: investmentClassName(t as never, 'reit') })
    const parts = [...column.querySelectorAll<HTMLElement>('[data-asset]')]
    expect(parts.map((part) => part.dataset.asset)).toEqual(['ABCD11', 'EFGH11'])
    const dot = (await rowOf('EFGH11')).querySelector<HTMLElement>('.rounded-full')
    expect(parts[1].style.backgroundColor).toBe(dot?.style.backgroundColor)
    expect(parts[1].style.backgroundColor).not.toBe(parts[0].style.backgroundColor)

    await userEvent.hover(column)
    const tooltip = await screen.findByRole('tooltip')
    expect(tooltip).toHaveTextContent('R$118.80')
    expect(within(tooltip).getByText('ABCD11').closest('li')).toHaveTextContent('R$98.80')
    expect(within(tooltip).getByText('EFGH11').closest('li')).toHaveTextContent('R$20.00')
    expect(within(tooltip).queryByText('XYZ')).not.toBeInTheDocument()
  })

  it('filters by currency, the received cards too', async () => {
    client.get.mockResolvedValue({ data: { primary_currency: 'BRL', people: PEOPLE, items: [{ ...FUND, payout_ids: ['p0'] }, { ...ETF, payout_ids: ['usd'] }] } })
    renderTab({ currency: ['USD'] }, [...PAYOUTS, { ...PAYOUTS[0], id: 'usd', currency: 'USD', amount: '1.40', amount_primary: '7.00' }])
    await rowOf('XYZ')
    expect(codes()).toEqual(['XYZ'])
    expect(donut()).toHaveTextContent('R$10.00')
    expect(card(`${t('payouts.received')} · ${t('payouts.currentHoldings')}`)).toHaveTextContent('R$7.00')
  })

  it('says when a dividend could not be read', async () => {
    client.get.mockResolvedValue({ data: { primary_currency: 'BRL', people: PEOPLE, items: [FUND, { ...ETF, monthly_income_primary: null }] } })
    renderTab()
    expect(await screen.findByText(t('payouts.assetsPartial'))).toBeVisible()
  })

  it('draws the month by asset, and by class or person', async () => {
    client.get.mockResolvedValue({ data: {
      primary_currency: 'BRL', people: PEOPLE, items: [BOND, ETF, FUND, { ...FUND, asset_id: 'a4', user_id: 'bia', monthly_income_primary: '1.20' }],
    } })
    renderTab()
    const list = (group: string) => screen.findByRole('list', { name: `${t('payouts.monthlyIncome')} · ${group}` })
    const texts = (element: HTMLElement) => within(element).getAllByRole('listitem').map((item) => item.textContent)
    // Two people's holdings of one asset are one slice, and a bond has none.
    expect(texts(await list(t('assets.colAsset')))).toEqual(['ABCD11R$100.0090.9%', 'XYZR$10.009.1%'])
    expect(texts(await list(t('investments.colClass')))).toHaveLength(2)
    await userEvent.click(screen.getByRole('button', { name: t('payouts.person') }))
    expect(texts(await list(t('payouts.person')))).toEqual(['R$98.80Ana89.8%', 'R$11.20Bia10.2%'])
  })

  it('opens the rest of the chart list and closes it again', async () => {
    const items = Array.from({ length: 12 }, (_, i) => ({ ...FUND, asset_id: `n${i}`, code: `N${i}` }))
    client.get.mockResolvedValue({ data: { primary_currency: 'BRL', people: PEOPLE, items } })
    renderTab()
    const list = await screen.findByRole('list', { name: new RegExp(t('assets.colAsset')) })
    expect(within(list).getAllByRole('listitem')).toHaveLength(10)
    await userEvent.click(screen.getByRole('button', { name: t('common.showMore', { count: 2 }) }))
    expect(within(list).getAllByRole('listitem')).toHaveLength(12)
    await userEvent.click(screen.getByRole('button', { name: t('common.showLess') }))
    expect(within(list).getAllByRole('listitem')).toHaveLength(10)
  })

  it('shows what the last whole month paid, of the rows only', async () => {
    const last = shiftMonth(currentMonth(), -1)
    const payouts = [
      { ...PAYOUTS[0], id: 'now', date: `${currentMonth()}-01`, amount_primary: '1000.00' },
      { ...PAYOUTS[0], id: 'a', date: `${last}-10`, amount_primary: '30.00' },
      { ...PAYOUTS[0], id: 'b', user_id: 'bia', date: `${last}-20`, amount_primary: '5.00' },
      { ...PAYOUTS[0], id: 'sold', code: 'SOLD11', asset_id: null, date: `${last}-28`, amount_primary: '2.00' },
    ]
    const label = `${t('payouts.received')} · ${monthLabel(last, 'en')}`
    client.get.mockResolvedValue({ data: {
      primary_currency: 'BRL', people: PEOPLE, items: [{ ...FUND, payout_ids: ['now', 'a'] }, { ...ETF, payout_ids: ['b'] }],
    } })
    const { unmount } = renderTab({}, payouts)
    await rowOf('XYZ')
    expect(card(label)).toHaveTextContent('R$35.00')
    expect(card(`${t('payouts.received')} · ${t('payouts.currentHoldings')}`)).toHaveTextContent('R$1,035.00')
    unmount()
    renderTab({ person: ['bia'] }, payouts)
    await rowOf('XYZ')
    expect(card(label)).toHaveTextContent('R$5.00')
  })

  it('opens what one asset paid under its row', async () => {
    client.get.mockResolvedValue({ data: {
      primary_currency: 'BRL', people: PEOPLE, items: [ETF, { ...FUND, payout_ids: PAYOUTS.slice(0, 13).map(({ id }) => id) }],
    } })
    renderTab()
    const name = `${t('payouts.title')}: ABCD11`
    const etf = await rowOf('XYZ')
    expect(within(etf).queryByRole('button')).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name }))
    const paid = screen.getByRole('table', { name })
    expect(within(paid).getByText('R$100.00')).toBeVisible()
    expect(within(paid).getAllByRole('row')).toHaveLength(13)
    await userEvent.click(screen.getByRole('button', { name: t('common.showMore', { count: 1 }) }))
    expect(within(paid).getByText('R$112.00')).toBeVisible()
    // Another payout of the code that the row does not count is not in it.
    expect(within(paid).queryByText('R$113.00')).not.toBeInTheDocument()
    // The row itself toggles too.
    await userEvent.click(await rowOf('ABCD11'))
    expect(screen.queryByRole('table', { name })).not.toBeInTheDocument()
  })

  it('opens on the biggest income and keeps the unknown last both ways', async () => {
    renderTab()
    await rowOf('XYZ')
    expect(codes()).toEqual(['ABCD11', 'XYZ', 'CDB1'])
    await userEvent.click(screen.getByRole('button', { name: t('payouts.perMonth') }))
    expect(codes()).toEqual(['XYZ', 'ABCD11', 'CDB1'])
    expect(screen.getByRole('columnheader', { name: t('payouts.perMonth') })).toHaveAttribute('aria-sort', 'ascending')
  })
})
