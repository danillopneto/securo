import type { ReactNode } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'

import PayoutIncomeCharts from '@/components/payout-income-charts'
import type { PayoutAsset } from '@/lib/payouts'
import { renderWithProviders, t } from '@/test/utils'

type Row = { key: string }
type BarProps = { name: string; fill: string; stackId: string; dataKey: (row: Row) => number }

const chart = vi.hoisted(() => ({ rows: [] as unknown[], bars: [] as unknown[] }))

vi.mock('recharts', async () => {
  const { createContext, useContext } = await import('react')
  const InBars = createContext(false)
  return {
    ResponsiveContainer: ({ children }: { children: ReactNode }) => <div>{children}</div>,
    PieChart: () => null,
    Pie: () => null,
    BarChart: ({ data, children }: { data: unknown[]; children: ReactNode }) => {
      chart.rows = data
      chart.bars = []
      return <InBars.Provider value>{children}</InBars.Provider>
    },
    Bar: (props: unknown) => { chart.bars.push(props); return null },
    XAxis: () => null,
    YAxis: () => null,
    /** Over the first column. */
    Tooltip: function Tooltip({ content }: { content: (props: unknown) => ReactNode }) {
      return useContext(InBars)
        ? <div data-testid="tooltip">{content({ active: true, payload: [{ payload: chart.rows[0] }] })}</div> : null
    },
  }
})
vi.mock('@/hooks/use-display-locale', () => ({ useDisplayLocale: () => 'en-US' }))
vi.mock('@/hooks/use-privacy-mode', () => ({ usePrivacyMode: () => ({ mask: (value: string) => value }) }))

const asset = (code: string, assetClass: string, user: string, month: string) =>
  ({ code, asset_class: assetClass, user_id: user, monthly_income_primary: month }) as PayoutAsset
const ITEMS = [
  asset('XYZ', 'etf', 'bia', '10.00'), asset('EFGH11', 'reit', 'bia', '20.00'), asset('ABCD11', 'reit', 'ana', '98.80'),
]
const bars = () => chart.bars as BarProps[]
const drawn = () => (chart.rows as Row[]).map((row) => [row.key, ...bars().map(({ dataKey }) => dataKey(row))])

beforeEach(() => {
  renderWithProviders(
    <PayoutIncomeCharts
      items={ITEMS} currency="BRL" colorOf={(code) => `color-${code}`}
      className={(value) => value} personName={(id) => id}
    />,
  )
})

describe("A month's income by class and person", () => {
  it("stacks each column's assets in the donut's colours", () => {
    expect(bars().map(({ name, fill }) => [name, fill]))
      .toEqual([['ABCD11', 'color-ABCD11'], ['EFGH11', 'color-EFGH11'], ['XYZ', 'color-XYZ']])
    expect(new Set(bars().map(({ stackId }) => stackId)).size).toBe(1)
    expect(drawn()).toEqual([['reit', 98.8, 20, 0], ['etf', 0, 0, 10]])
  })

  it('says what each asset of the column brings, and each column in text', () => {
    const lines = within(screen.getByTestId('tooltip')).getAllByRole('listitem', { hidden: true })
    expect(lines.map((line) => line.textContent)).toEqual(['ABCD11R$98.80', 'EFGH11R$20.00'])
    const columns = screen.getByRole('list', { name: new RegExp(t('investments.colClass')) })
    expect(within(columns).getAllByRole('listitem').map((column) => column.textContent))
      .toEqual(['R$118.80reit92.2%', 'R$10.00etf7.8%'])
  })

  it('does the same by person', async () => {
    await userEvent.click(screen.getByText(t('payouts.person'), { selector: 'button' }))
    expect(drawn()).toEqual([['ana', 98.8, 0, 0], ['bia', 0, 20, 10]])
  })
})
