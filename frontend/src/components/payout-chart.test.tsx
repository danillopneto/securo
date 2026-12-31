import type { ReactNode } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, within } from '@testing-library/react'

import PayoutChart from '@/components/payout-chart'
import type { PayoutBucket } from '@/lib/payouts'
import { renderWithProviders, t } from '@/test/utils'

type Row = { from: string; fillOpacity: number }
type BarProps = { name: string; stackId: string; fill: string; dataKey: (row: Row) => number; onClick: (entry: { payload: Row }) => void }

const chart = vi.hoisted(() => ({ rows: [] as unknown[], bars: [] as unknown[], hovered: 0 }))
const privacy = vi.hoisted(() => ({ on: false }))
const display = vi.hoisted(() => ({ narrow: false }))

vi.mock('recharts', () => ({
  ResponsiveContainer: ({ children }: { children: ReactNode }) => <div>{children}</div>,
  BarChart: ({ data, children }: { data: unknown[]; children: ReactNode }) => {
    chart.rows = data
    chart.bars = []
    return <div>{children}</div>
  },
  Bar: (props: unknown) => { chart.bars.push(props); return null },
  XAxis: () => null,
  YAxis: ({ tickFormatter }: { tickFormatter: (value: number) => string }) => <i data-testid="axis">{tickFormatter(90)}</i>,
  Tooltip: ({ content }: { content: (props: unknown) => ReactNode }) => (
    <div data-testid="tooltip">{content({ active: true, payload: [{ payload: chart.rows[chart.hovered] }] })}</div>
  ),
}))
vi.mock('@/hooks/use-media-query', () => ({ useMediaQuery: () => display.narrow }))
vi.mock('@/hooks/use-display-locale', () => ({ useDisplayLocale: () => 'en-US' }))
vi.mock('@/hooks/use-privacy-mode', () => ({
  usePrivacyMode: () => ({ privacyMode: privacy.on, mask: (value: string) => (privacy.on ? '•••' : value) }),
}))

const bucket = (from: string, paid: [string, number][]): PayoutBucket => ({
  from, to: from, total: paid.reduce((sum, [, value]) => sum + value, 0), assets: paid.map(([key, value]) => ({ key, value })),
})
const BUCKETS = [
  bucket('2026-01-01', [['BIG11', 30], ['TINY3', 5]]),
  bucket('2026-02-01', []),
  bucket('2026-03-01', [['TINY3', 8]]),
]
const onSelect = vi.fn()
const draw = (over: Partial<Parameters<typeof PayoutChart>[0]> = {}) => renderWithProviders(
  <PayoutChart
    buckets={BUCKETS} currency="BRL" selected={null} onSelect={onSelect}
    tickOf={(from) => from} nameOf={({ from }) => `Month ${from}`} colorOf={(code) => `color-${code}`} {...over}
  />,
)
const bars = () => chart.bars as BarProps[]
const rows = () => chart.rows as Row[]

beforeEach(() => {
  vi.clearAllMocks()
  chart.hovered = 0
  privacy.on = false
  display.narrow = false
})

describe('The payouts chart', () => {
  it('stacks one series per asset, each in its colour, the largest at the bottom', () => {
    draw()
    expect(bars().map(({ name, fill }) => [name, fill])).toEqual([['BIG11', 'color-BIG11'], ['TINY3', 'color-TINY3']])
    expect(new Set(bars().map(({ stackId }) => stackId)).size).toBe(1)
    expect(rows().map((row) => bars().map(({ dataKey }) => dataKey(row)))).toEqual([[30, 5], [0, 0], [0, 8]])
  })

  it('says the total and what each asset paid', () => {
    draw()
    const tooltip = screen.getByTestId('tooltip')
    expect(tooltip).toHaveTextContent('Month 2026-01-01R$35.00')
    expect(within(tooltip).getAllByRole('listitem').map((row) => row.textContent)).toEqual(['BIG11R$30.00', 'TINY3R$5.00'])
  })

  it('says nothing over a month that paid nothing', () => {
    chart.hovered = 1
    draw()
    expect(screen.getByTestId('tooltip')).toBeEmptyDOMElement()
  })

  it.each([['a computer', false, 30], ['a phone', true, 12]])('adds up in one line the assets that do not fit on %s', (_, narrow, shown) => {
    display.narrow = narrow
    draw({ buckets: [bucket('2026-01-01', Array.from({ length: 40 }, (_, i) => [`A${i}`, 1]))] })
    const lines = within(screen.getByTestId('tooltip')).getAllByRole('listitem')
    expect(lines).toHaveLength(shown)
    const rest = 41 - shown
    expect(lines[shown - 1]).toHaveTextContent(`${t('reports.other')} (${rest})R$${rest}.00`)
  })

  it('fades the bars that were not picked, and a click picks one', () => {
    draw({ selected: '2026-03-01' })
    expect(rows().map(({ fillOpacity }) => fillOpacity)).toEqual([0.35, 0.35, 1])
    bars()[0].onClick({ payload: rows()[0] })
    expect(onSelect).toHaveBeenCalledWith('2026-01-01')
  })

  it('hides every amount in privacy mode', () => {
    privacy.on = true
    draw()
    expect(screen.getByTestId('axis')).toBeEmptyDOMElement()
    expect(screen.getByTestId('tooltip')).not.toHaveTextContent('R$')
  })
})
