import { useId, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Pie, PieChart, Tooltip } from 'recharts'

import { Hint } from '@/components/ui/tooltip'
import { useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { formatCurrency, ltrAmount } from '@/lib/format'
import {
  allocationSlices, dayBars, groupStocks, profitBars, SLICE_COLORS, sliceSlots,
  type ProfitMeasure, type ProfitUnit, type StockChartView, type StockGroupKey,
} from '@/lib/stock-charts'
import { compareWithIndices, marketNameKey, type MarketItem } from '@/lib/market-watch'
import { formatPercent, toneOf, type HoldingLike } from '@/lib/stock-market'
import { cn } from '@/lib/utils'

const REST_COLOR = 'var(--chart-muted)'
const DONUT = 220

export function Choice<T extends string>({ label, value, options, onChange }: {
  label: string
  value: T
  options: { value: T; name: string }[]
  onChange: (value: T) => void
}) {
  return (
    <div role="group" aria-label={label} className="inline-flex overflow-hidden rounded-lg border border-border bg-card">
      {options.map((option) => (
        <button
          key={option.value}
          type="button"
          aria-pressed={value === option.value}
          onClick={() => onChange(option.value)}
          className={cn(
            'cursor-pointer px-3 py-1.5 text-xs font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring',
            value === option.value
              ? 'bg-foreground text-background'
              : 'text-muted-foreground hover:bg-muted hover:text-foreground',
          )}
        >
          {option.name}
        </button>
      ))}
    </div>
  )
}

/** Where the money is and what it earned, over the holdings the filters leave. */
export default function StockCharts({ positions, shown, primary, view, onViewChange, typeName, nameOfClass, showDay = false, market = [] }: {
  /** The whole portfolio, which fixes the colours. */
  positions: HoldingLike[]
  shown: HoldingLike[]
  primary: string
  view: StockChartView
  onViewChange: (view: StockChartView) => void
  typeName: (type: string) => string
  /** The name of a class, where holdings have one to group by. */
  nameOfClass?: (assetClass: string) => string
  /** Draw what each group added to today's result (the stock market page only). */
  showDay?: boolean
  /** The indices to compare today's parts with (ADR F0021); none without the switch. */
  market?: MarketItem[]
}) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const { mask } = usePrivacyMode()
  const allocationId = useId()
  const profitId = useId()
  const dayId = useId()
  const compareId = useId()
  const { currency, groups, partial } = useMemo(
    () => groupStocks(shown, view.group, primary), [shown, view.group, primary])
  const slices = useMemo(() => allocationSlices(groups), [groups])
  const slots = useMemo(
    () => sliceSlots(groupStocks(positions, view.group, primary).groups, slices),
    [positions, view.group, primary, slices])
  const { bars, zero } = useMemo(() => profitBars(groups, view.unit, view.measure), [groups, view.unit, view.measure])
  const day = useMemo(() => dayBars(shown, view.group, primary), [shown, view.group, primary])
  const comparisons = useMemo(() => (showDay ? compareWithIndices(shown, market) : []), [showDay, shown, market])
  // With nothing recorded, both measures would draw the same bars.
  const hasPayouts = groups.some((group) => !!group.payouts)

  // The row under the pointer, whose slice stands out: with many, some colours are close.
  const [pointed, setPointed] = useState<string | null>(null)

  const nameOf = (key: string) => {
    if (view.group === 'class') return nameOfClass?.(key) ?? key
    if (view.group === 'type') return typeName(key)
    return key || t('assets.noWallet')
  }
  const money = (value: number | null) => (value == null ? '—' : mask(formatCurrency(value, currency, locale)))
  const share = (value: number | null) => (value == null ? '—' : ltrAmount(new Intl.NumberFormat(locale, {
    style: 'percent', minimumFractionDigits: 1, maximumFractionDigits: 1,
  }).format(value / 100)))

  const parts = slices.map((slice) => {
    const slot = slots.get(slice.key)
    return {
      ...slice,
      name: nameOf(slice.key),
      fill: slot == null ? REST_COLOR : SLICE_COLORS[slot],
      fillOpacity: pointed == null || pointed === slice.key ? 1 : 0.25,
    }
  })
  const groupings: { value: StockGroupKey; name: string }[] = [
    ...(nameOfClass ? [{ value: 'class' as const, name: t('investments.colClass') }] : []),
    { value: 'type', name: t('assets.type') },
    { value: 'wallet', name: t('assets.wallet') },
    { value: 'asset', name: t('assets.colAsset') },
  ]
  // A bond's year is at the end of its name, so names longer than a ticker get room.
  const longNames = [...bars, ...(showDay ? day.bars : [])].some((bar) => nameOf(bar.key).length > 14)
  const total = parts.reduce((sum, part) => sum + part.value, 0)

  return (
    <div>
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <span className="text-xs text-muted-foreground">{t('stockMarket.groupBy')}</span>
        <Choice<StockGroupKey>
          label={t('stockMarket.groupBy')}
          value={view.group}
          onChange={(group) => onViewChange({ ...view, group })}
          options={groupings}
        />
      </div>
      <div className="grid items-start gap-4 lg:grid-cols-2">
        <section aria-labelledby={allocationId} className="min-w-0 rounded-xl border border-border bg-card p-4 shadow-sm">
          <h2 id={allocationId} className="text-sm font-semibold">{t('stockMarket.allocation')}</h2>
          {parts.length === 0 ? (
            <p className="py-8 text-center text-sm text-muted-foreground">{t('stockMarket.noChartData')}</p>
          ) : (
            <>
              {/* The table under it says the same in text. */}
              <div aria-hidden="true" dir="ltr" className="relative mx-auto my-4" style={{ width: DONUT, height: DONUT }}>
                <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center text-center">
                  <span className="text-[11px] text-muted-foreground">{t('stockMarket.total')}</span>
                  <span className="text-sm font-semibold tabular-nums">{money(total)}</span>
                </div>
                <PieChart width={DONUT} height={DONUT} accessibilityLayer={false}>
                  <Pie
                    data={parts}
                    dataKey="value"
                    nameKey="name"
                    innerRadius={72}
                    outerRadius={106}
                    startAngle={90}
                    endAngle={-270}
                    stroke="var(--card)"
                    strokeWidth={2}
                    rootTabIndex={-1}
                    // Pointing at a row redraws the slices, and an animation would start over
                    // each time, showing sizes that are not theirs.
                    isAnimationActive={false}
                  />
                  <Tooltip content={({ active, payload }) => {
                    const part = payload?.[0]?.payload as (typeof parts)[number] | undefined
                    if (!active || !part) return null
                    return (
                      <div className="w-max max-w-60 rounded-xl border border-border bg-card px-3 py-2 text-xs shadow-md">
                        <p className="font-semibold">{part.name}</p>
                        <p className="whitespace-nowrap tabular-nums">{money(part.value)} · {share(part.share)}</p>
                      </div>
                    )
                  }} />
                </PieChart>
              </div>
              <table className="w-full text-xs tabular-nums sm:text-sm" aria-labelledby={allocationId}>
                <thead>
                  <tr className="text-xs text-muted-foreground [&>th]:pb-1.5 [&>th]:font-medium">
                    <th scope="col" className="text-start">
                      {groupings.find(({ value }) => value === view.group)?.name}
                    </th>
                    <th scope="col" className="ps-3 text-end">{t('stockMarket.colValue')}</th>
                    <th scope="col" className="ps-3 text-end">{t('stockMarket.shareNow')}</th>
                    <th scope="col" className="ps-3 text-end">{t('stockMarket.shareInvested')}</th>
                  </tr>
                </thead>
                <tbody>
                  {parts.map((part) => (
                    <tr
                      key={part.key}
                      onMouseEnter={() => setPointed(part.key)}
                      onMouseLeave={() => setPointed(null)}
                      className="border-t border-border transition-colors hover:bg-muted/60 [&>td]:py-1.5"
                    >
                      <th scope="row" className="py-1.5 text-start font-medium">
                        <span className="flex items-center gap-2">
                          <span aria-hidden="true" className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ backgroundColor: part.fill }} />
                          <span className="line-clamp-2 min-w-0 [overflow-wrap:anywhere]">{part.name}</span>
                        </span>
                      </th>
                      <td className="whitespace-nowrap ps-3 text-end">{money(part.value)}</td>
                      <td className="ps-3 text-end font-semibold">{share(part.share)}</td>
                      <td className="ps-3 text-end text-muted-foreground">{share(part.investedShare)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          )}
        </section>

        <section aria-labelledby={profitId} className="min-w-0 rounded-xl border border-border bg-card p-4 shadow-sm">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <h2 id={profitId} className="text-sm font-semibold">{t('stockMarket.profitAndLoss')}</h2>
            <div className="flex flex-wrap items-center gap-2">
              {hasPayouts && (
                <Choice<ProfitMeasure>
                  label={t('stockMarket.colProfit')}
                  value={view.measure}
                  onChange={(measure) => onViewChange({ ...view, measure })}
                  options={[
                    { value: 'profit', name: t('stockMarket.colProfit') },
                    { value: 'withPayouts', name: t('stockMarket.withPayouts') },
                  ]}
                />
              )}
              <Choice<ProfitUnit>
                label={t('stockMarket.profitUnit')}
                value={view.unit}
                onChange={(unit) => onViewChange({ ...view, unit })}
                options={[{ value: 'amount', name: currency }, { value: 'percent', name: '%' }]}
              />
            </div>
          </div>
          {bars.length === 0 ? (
            <p className="py-8 text-center text-sm text-muted-foreground">{t('stockMarket.noChartData')}</p>
          ) : (
            <ul aria-labelledby={profitId} className="text-sm">
              {bars.map((bar) => (
                <li key={bar.key}>
                  <Hint label={(
                    <span className="grid grid-cols-[auto_auto] gap-x-4 gap-y-0.5 tabular-nums">
                      <span className="col-span-2 font-semibold">{nameOf(bar.key)}</span>
                      <span>{t('assets.colInvested')}</span><span className="text-end">{money(bar.invested)}</span>
                      <span>{t('stockMarket.colValue')}</span><span className="text-end">{money(bar.value)}</span>
                      <span>{t('stockMarket.colProfit')}</span>
                      <span className="text-end">{money(bar.profit)} ({formatPercent(bar.profitPct, locale)})</span>
                      {hasPayouts && (
                        <>
                          <span>{t('payouts.title')}</span><span className="text-end">{money(bar.payouts)}</span>
                        </>
                      )}
                    </span>
                  )}>
                    <div
                      // Focusable so that the keyboard reaches the figures in the hint.
                      tabIndex={0}
                      className={cn(
                        'grid items-center gap-3 rounded-md px-1 transition-colors hover:bg-muted/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                        longNames
                          ? 'grid-cols-[minmax(0,7.5rem)_minmax(0,1fr)_6.5rem] sm:grid-cols-[minmax(0,12rem)_minmax(0,1fr)_7rem]'
                          : 'grid-cols-[minmax(0,5.5rem)_minmax(0,1fr)_6.5rem] sm:grid-cols-[minmax(0,8rem)_minmax(0,1fr)_7rem]',
                      )}
                    >
                      <span className={cn('my-1.5', longNames ? 'line-clamp-2 leading-tight [overflow-wrap:anywhere]' : 'truncate')}>{nameOf(bar.key)}</span>
                      <span aria-hidden="true" dir="ltr" className="relative h-full min-h-8">
                        <span className="absolute inset-y-0 w-px bg-border" style={{ left: `${zero}%` }} />
                        <span
                          className={cn('absolute top-1/2 h-3 -translate-y-1/2', bar.amount < 0 ? 'rounded-s-[4px]' : 'rounded-e-[4px]')}
                          style={{
                            left: `${bar.start}%`,
                            width: `${bar.size}%`,
                            // A small result stays visible; an exact zero draws nothing.
                            minWidth: bar.amount === 0 ? 0 : 2,
                            backgroundColor: bar.amount < 0 ? 'var(--chart-expense)' : 'var(--chart-income)',
                          }}
                        />
                      </span>
                      <span className={cn('whitespace-nowrap text-end font-medium tabular-nums', toneOf(bar.amount))}>
                        {view.unit === 'amount' ? money(bar.amount) : formatPercent(bar.amount, locale)}
                      </span>
                    </div>
                  </Hint>
                </li>
              ))}
            </ul>
          )}
        </section>
        {showDay && (
          <section aria-labelledby={dayId} className="min-w-0 rounded-xl border border-border bg-card p-4 shadow-sm lg:col-span-2">
            <h2 id={dayId} className="mb-3 text-sm font-semibold">{t('stockMarket.dayContribution')}</h2>
            {day.bars.length === 0 ? (
              <p className="py-8 text-center text-sm text-muted-foreground">{t('stockMarket.noChartData')}</p>
            ) : (
              <ul aria-labelledby={dayId} className="text-sm">
                {day.bars.map((bar) => (
                  <li key={bar.key}>
                    <div className={cn(
                      'grid items-center gap-3 rounded-md px-1 transition-colors hover:bg-muted/60',
                      longNames
                        ? 'grid-cols-[minmax(0,7.5rem)_minmax(0,1fr)_8rem] sm:grid-cols-[minmax(0,12rem)_minmax(0,1fr)_9rem]'
                        : 'grid-cols-[minmax(0,5.5rem)_minmax(0,1fr)_8rem] sm:grid-cols-[minmax(0,8rem)_minmax(0,1fr)_9rem]',
                    )}>
                      <span className={cn('my-1.5', longNames ? 'line-clamp-2 leading-tight [overflow-wrap:anywhere]' : 'truncate')}>{nameOf(bar.key)}</span>
                      <span aria-hidden="true" dir="ltr" className="relative h-full min-h-8">
                        <span className="absolute inset-y-0 w-px bg-border" style={{ left: `${day.zero}%` }} />
                        <span
                          className={cn('absolute top-1/2 h-3 -translate-y-1/2', bar.amount < 0 ? 'rounded-s-[4px]' : 'rounded-e-[4px]')}
                          style={{
                            left: `${bar.start}%`,
                            width: `${bar.size}%`,
                            minWidth: bar.amount === 0 ? 0 : 2,
                            backgroundColor: bar.amount < 0 ? 'var(--chart-expense)' : 'var(--chart-income)',
                          }}
                        />
                      </span>
                      {/* The figures are text, so they need no hint to be read. */}
                      <span className={cn('whitespace-nowrap text-end font-medium tabular-nums', toneOf(bar.amount))}>
                        {mask(formatCurrency(bar.amount, day.currency, locale))}
                        <span className="block text-[11px] font-normal">{formatPercent(bar.pct, locale)}</span>
                      </span>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </section>
        )}
        {comparisons.length > 0 && (
          <IndexComparison id={compareId} comparisons={comparisons} locale={locale} />
        )}
      </div>
      {(partial || (showDay && day.partial)) && <p className="mt-2 text-xs text-muted-foreground">{t('stockMarket.partialTotal')}</p>}
    </div>
  )
}

/** Each part of the portfolio beside its index today: the same scale for all,
 * holding zero, the part in the result's colours and the index in grey. */
function IndexComparison({ id, comparisons, locale }: {
  id: string
  comparisons: ReturnType<typeof compareWithIndices>
  locale: string
}) {
  const { t } = useTranslation()
  const values = comparisons.flatMap((row) => [row.mine, row.theirs])
  const low = Math.min(0, ...values)
  const span = Math.max(0, ...values) - low || 1
  const at = (value: number) => ((value - low) / span) * 100
  const points = (value: number) => ltrAmount(new Intl.NumberFormat(locale, {
    minimumFractionDigits: 2, maximumFractionDigits: 2,
  }).format(value))
  const bar = (value: number, color: string) => (
    <span aria-hidden="true" dir="ltr" className="relative h-full min-h-6">
      <span className="absolute inset-y-0 w-px bg-border" style={{ left: `${at(0)}%` }} />
      <span
        className={cn('absolute top-1/2 h-3 -translate-y-1/2', value < 0 ? 'rounded-s-[4px]' : 'rounded-e-[4px]')}
        style={{
          left: `${at(Math.min(0, value))}%`,
          width: `${(Math.abs(value) / span) * 100}%`,
          minWidth: value === 0 ? 0 : 2,
          backgroundColor: color,
        }}
      />
    </span>
  )
  const row = 'grid grid-cols-[minmax(0,9rem)_minmax(0,1fr)_4.5rem] items-center gap-3 px-1 sm:grid-cols-[minmax(0,12rem)_minmax(0,1fr)_5rem]'
  return (
    <section aria-labelledby={id} className="min-w-0 rounded-xl border border-border bg-card p-4 shadow-sm lg:col-span-2">
      <h2 id={id} className="mb-3 text-sm font-semibold">{t('stockMarket.vsIndices')}</h2>
      <ul aria-labelledby={id} className="space-y-3 text-sm">
        {comparisons.map((item) => {
          const index = t(marketNameKey(item.index))
          const diff = item.mine - item.theirs
          return (
            <li key={item.key}>
              <p className="mb-1 text-xs font-medium">{t(`stockMarket.compare.${item.key}`)}</p>
              <div className={row}>
                <span className="truncate text-muted-foreground">{t(`stockMarket.compareMine.${item.key}`)}</span>
                {bar(item.mine, item.mine < 0 ? 'var(--chart-expense)' : 'var(--chart-income)')}
                <span className={cn('text-end font-medium tabular-nums', toneOf(item.mine))}>{formatPercent(item.mine, locale)}</span>
              </div>
              <div className={row}>
                <span className="truncate text-muted-foreground">{index}</span>
                {bar(item.theirs, 'var(--chart-muted)')}
                <span className={cn('text-end font-medium tabular-nums', toneOf(item.theirs))}>{formatPercent(item.theirs, locale)}</span>
              </div>
              <p className="mt-1 px-1 text-xs text-muted-foreground">
                {t(diff >= 0 ? 'stockMarket.aboveIndex' : 'stockMarket.belowIndex', { index, points: points(Math.abs(diff)) })}
              </p>
            </li>
          )
        })}
      </ul>
    </section>
  )
}
