// Where a month's income comes from (ADR F0013): by asset, and by class or person.
import { useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Bar, BarChart, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'

import { PayoutTooltipBody } from '@/components/payout-tooltip'
import { Choice } from '@/components/stock-charts'
import { Button } from '@/components/ui/button'
import { useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { formatCurrency, ltrAmount } from '@/lib/format'
import { incomeBy, type PayoutAsset } from '@/lib/payouts'
import { toneOf } from '@/lib/stock-market'
import { cn } from '@/lib/utils'

const DONUT = 220
// The table under the charts has every asset; this list is the donut's legend.
const LEGEND_SIZE = 10

export default function PayoutIncomeCharts({ items, currency, colorOf, className, personName }: {
  items: PayoutAsset[]
  currency: string
  /** The asset's colour, the same one it has in the table. */
  colorOf: (code: string) => string
  className: (assetClass: string) => string
  personName: (userId: string) => string
}) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const { mask } = usePrivacyMode()
  const assetId = useId()
  const groupId = useId()
  const [chosen, setChosen] = useState<'class' | 'person'>('class')
  const [whole, setWhole] = useState(false)
  // The row under the pointer, whose slice stands out: with many, some colours are close.
  const [pointed, setPointed] = useState<string | null>(null)

  const slices = incomeBy(items, (item) => item.code).map((slice) => ({
    ...slice,
    fill: colorOf(slice.key),
    fillOpacity: pointed == null || pointed === slice.key ? 1 : 0.25,
  }))
  const byClass = incomeBy(items, (item) => item.asset_class)
  const byPerson = incomeBy(items, (item) => item.user_id)
  const group = byPerson.length > 1 ? chosen : 'class'
  const columns = group === 'class' ? byClass : byPerson
  const rows = columns.map(({ key, value }) => {
    const parts = incomeBy(
      items.filter((item) => (group === 'class' ? item.asset_class : item.user_id) === key), (item) => item.code)
    return { key, value, parts, brings: new Map(parts.map((part) => [part.key, part.value])) }
  })
  type Row = (typeof rows)[number]
  const nameOf = group === 'class' ? className : personName
  // One column says nothing the donut's total does not.
  const compares = byClass.length > 1 || byPerson.length > 1
  const total = slices.reduce((sum, slice) => sum + slice.value, 0)

  const money = (value: number) => mask(formatCurrency(value, currency, locale))
  const share = (value: number) => ltrAmount(new Intl.NumberFormat(locale, {
    style: 'percent', minimumFractionDigits: 1, maximumFractionDigits: 1,
  }).format(value / 100))

  if (slices.length === 0) return null
  return (
    <div className={cn('grid gap-4', compares && 'lg:grid-cols-[3fr_2fr]')}>
      <section aria-labelledby={assetId} className="min-w-0 rounded-xl border border-border bg-card p-4 shadow-sm">
        <h2 id={assetId} className="text-sm font-semibold">{t('payouts.monthlyIncome')} · {t('assets.colAsset')}</h2>
        <div className="mt-4 flex flex-col items-center gap-x-8 gap-y-4 sm:flex-row sm:items-start">
          {/* The list beside it says the same in text. */}
          <div aria-hidden="true" dir="ltr" className="relative shrink-0" style={{ width: DONUT, height: DONUT }}>
            <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center text-center">
              <span className="text-[11px] text-muted-foreground">{t('payouts.perMonth')}</span>
              <span className={cn('text-base font-semibold tabular-nums', toneOf(total))}>{money(total)}</span>
            </div>
            <PieChart width={DONUT} height={DONUT} accessibilityLayer={false}>
              <Pie
                data={slices} dataKey="value" nameKey="key" innerRadius={72} outerRadius={106}
                startAngle={90} endAngle={-270} stroke="var(--card)" strokeWidth={slices.length > 1 ? 2 : 0} rootTabIndex={-1}
                // Pointing at a row redraws the slices, and an animation would start over each time.
                isAnimationActive={false}
              />
              <Tooltip content={({ active, payload }) => {
                const slice = payload?.[0]?.payload as (typeof slices)[number] | undefined
                if (!active || !slice) return null
                return (
                  <div className="w-max rounded-xl border border-border bg-card px-3 py-2 text-xs shadow-md">
                    <p className="font-semibold">{slice.key}</p>
                    <p className="whitespace-nowrap tabular-nums">{money(slice.value)} · {share(slice.share)}</p>
                  </div>
                )
              }} />
            </PieChart>
          </div>
          <div className="w-full min-w-0 flex-1">
            <ul aria-labelledby={assetId} className="text-sm tabular-nums">
              {(whole ? slices : slices.slice(0, LEGEND_SIZE)).map((slice) => (
                <li
                  key={slice.key}
                  onMouseEnter={() => setPointed(slice.key)}
                  onMouseLeave={() => setPointed(null)}
                  className="flex items-center gap-2 rounded-md px-1 py-1 transition-colors hover:bg-muted/60"
                >
                  <span aria-hidden="true" className="size-2.5 shrink-0 rounded-full" style={{ backgroundColor: slice.fill }} />
                  <span className="min-w-0 flex-1 truncate">{slice.key}</span>
                  <span className={cn('font-medium', toneOf(slice.value))}>{money(slice.value)}</span>
                  <span className="w-14 text-end text-xs text-muted-foreground">{share(slice.share)}</span>
                </li>
              ))}
            </ul>
            {slices.length > LEGEND_SIZE && (
              <Button variant="ghost" size="sm" className="mt-1" aria-expanded={whole} onClick={() => setWhole(!whole)}>
                {whole ? t('common.showLess') : t('common.showMore', { count: slices.length - LEGEND_SIZE })}
              </Button>
            )}
          </div>
        </div>
      </section>

      {compares && (
        <section aria-labelledby={groupId} className="flex min-w-0 flex-col rounded-xl border border-border bg-card p-4 shadow-sm">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 id={groupId} className="text-sm font-semibold">
              {t('payouts.monthlyIncome')} · {t(group === 'class' ? 'investments.colClass' : 'payouts.person')}
            </h2>
            {byPerson.length > 1 && (
              <Choice
                label={t('stockMarket.groupBy')}
                value={group}
                onChange={setChosen}
                options={[
                  { value: 'class', name: t('investments.colClass') },
                  { value: 'person', name: t('payouts.person') },
                ]}
              />
            )}
          </div>
          {/* The same bars and the same box as the history's chart. The list under it says each column in text. */}
          <div aria-hidden="true" dir="ltr" className="relative mt-4 min-h-56 flex-1 border-b border-border">
            <div className="absolute inset-0">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={rows} margin={{ top: 8, right: 0, bottom: 0, left: 0 }} accessibilityLayer={false}>
                  <XAxis dataKey="key" hide />
                  <YAxis hide />
                  <Tooltip
                    cursor={{ fill: 'var(--muted)', stroke: 'none' }}
                    wrapperStyle={{ zIndex: 10 }}
                    content={({ active, payload }) => {
                      const row = payload?.[0]?.payload as Row | undefined
                      if (!active || !row) return null
                      return (
                        <div className="rounded-xl border border-border bg-card px-3 py-2 text-foreground shadow-md">
                          <PayoutTooltipBody title={nameOf(row.key)} total={row.value} parts={row.parts} colorOf={colorOf} money={money} narrow />
                        </div>
                      )
                    }}
                  />
                  {slices.map(({ key }) => (
                    <Bar
                      key={key} name={key} dataKey={(row: Row) => row.brings.get(key) ?? 0} stackId="income"
                      fill={colorOf(key)} maxBarSize={64} isAnimationActive={false}
                    />
                  ))}
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>
          {/* As wide as the chart's columns, so each stands under its own. */}
          <ul aria-labelledby={groupId} className="flex">
            {columns.map((column) => (
              <li key={column.key} className="flex min-w-0 flex-1 flex-col px-1 pt-1.5 text-center text-xs">
                <span className={cn('font-semibold tabular-nums', toneOf(column.value))}>{money(column.value)}</span>
                <span className="truncate text-muted-foreground">{nameOf(column.key)}</span>
                <span className="text-muted-foreground tabular-nums">{share(column.share)}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  )
}
