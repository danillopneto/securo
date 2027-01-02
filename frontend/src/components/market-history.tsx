// A product's price over time in each supermarket, drawn like the stock market
// page's charts (ADR F0072). A fall is green and a rise red: here it is what
// one pays. Circles are what this workspace paid.
import { useMemo, useState } from 'react'
import { ChevronDown } from 'lucide-react'
import { Area, CartesianGrid, ComposedChart, Line, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'

import { FlyerAnchor, MarketDot } from '@/components/market-price-rows'
import { Hint } from '@/components/ui/tooltip'
import { useDisplayLocale } from '@/hooks/use-display-locale'
import { useMarketText } from '@/hooks/use-market-text'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { formatPercent } from '@/lib/stock-market'
import {
  buildHistory, HISTORY_RANGES, marketColor, type HistoryRange, type MarketProductDetail, type Period,
} from '@/lib/supermarket-prices'
import { cn } from '@/lib/utils'

const HEIGHT = 200
const LONG_SPAN_DAYS = 200
const TICK = { fontSize: 11, fill: 'var(--muted-foreground)' }
const CELL = 'px-4 py-3 text-end tabular-nums'

/** A fall is good news for who buys. */
const toneOf = (move: number) =>
  move === 0 ? undefined : move < 0 ? 'text-emerald-700 dark:text-emerald-400' : 'text-rose-700 dark:text-rose-400'

export function MarketHistory({ product }: { product: MarketProductDetail }) {
  const { t, money, date, today } = useMarketText()
  const locale = useDisplayLocale()
  const { privacyMode } = usePrivacyMode()
  const [range, setRange] = useState<HistoryRange>('3m')
  const [only, setOnly] = useState<string | null>(null)
  const history = useMemo(() => buildHistory(product, range, today), [product, range, today])
  const currency = product.prices[0]?.currency ?? 'BRL'
  const shown = history.series.filter((one) => only === null || one.market === only)
  const single = shown.length === 1 ? shown[0] : null
  // The place of a circle says the amount as much as its text does.
  const paid = privacyMode ? [] : history.paid

  if (shown.length === 0) return null

  const rows = history.days.map((day, index) => ({
    day, index,
    ...Object.fromEntries(shown.map((one) => [one.market, one.points[index]?.price ?? null])),
    paid: null as number | null,
  }))
  for (const mark of paid) rows[mark.index].paid = Number(mark.paid.price)
  const values = [...shown.flatMap((one) => [one.lowest, one.highest]), ...paid.map((mark) => Number(mark.paid.price))]
  const low = Math.min(...values)
  const high = Math.max(...values)
  const pad = (high - low) * 0.08 || high * 0.05
  const long = history.days.length > LONG_SPAN_DAYS
  const full = (day: string) => date(day, { day: '2-digit', month: 'short', year: 'numeric' })
  const color = single ? (single.last > single.first ? 'var(--chart-expense)' : 'var(--chart-income)') : ''
  const pick = 'min-h-11 cursor-pointer rounded-md px-3 text-xs font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring sm:min-h-8'

  return (
    <section aria-labelledby="market-history" className="space-y-3 rounded-xl border bg-card p-4">
      <h2 id="market-history" className="text-sm font-medium">{t('marketPrices.history')}</h2>
      <div role="group" aria-label={t('stockMarket.chartPeriod', { name: product.name })} className="flex flex-wrap gap-1">
        {HISTORY_RANGES.map((item) => (
          <Hint key={item.key} label={t(item.hint)}>
            <button type="button" aria-pressed={range === item.key} onClick={() => setRange(item.key)}
              className={cn(pick, 'min-w-12', range === item.key
                ? 'bg-primary text-primary-foreground' : 'text-muted-foreground hover:bg-muted hover:text-foreground')}>
              {t(item.label)}
            </button>
          </Hint>
        ))}
      </div>
      {history.series.length > 1 && (
        <div role="group" aria-label={t('marketPrices.market')} className="flex flex-wrap gap-2">
          {[null, ...history.series].map((one) => {
            const on = only === (one?.market ?? null)
            return (
              <button key={one?.market ?? ''} type="button" aria-pressed={on} onClick={() => setOnly(one?.market ?? null)}
                className={cn(pick, 'inline-flex items-center gap-2 border', on
                  ? 'border-primary bg-accent text-accent-foreground' : 'hover:bg-muted')}>
                {one && <MarketDot market={one.market} />}{one?.name ?? t('marketPrices.allMarkets')}
              </button>
            )
          })}
        </div>
      )}
      <figure className="m-0 space-y-2">
        <figcaption className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted-foreground">
          <span>{t('stockMarket.since', { date: full(history.days[0]) })}</span>
          {shown.map((one) => {
            const move = one.last - one.first
            return (
              <span key={one.market} className="flex items-center gap-1.5 tabular-nums">
                <MarketDot market={one.market} />
                <span className="font-medium text-foreground">{money(one.last, currency)}</span>
                <span className={cn('font-medium', toneOf(move))}>
                  {move !== 0 && <span aria-hidden="true">{move < 0 ? '▼ ' : '▲ '}</span>}
                  {formatPercent((move / one.first) * 100, locale)}
                </span>
              </span>
            )
          })}
          {paid.length > 0 && (
            <span className="flex items-center gap-1.5">
              <span aria-hidden="true" className="size-2.5 rounded-full border-2 border-foreground bg-card" />{t('marketPrices.paid')}
            </span>
          )}
        </figcaption>
        {/* The table under it says the same in text. */}
        <div aria-hidden="true" dir="ltr" style={{ height: HEIGHT }}>
          <ResponsiveContainer width="100%" height="100%">
            <ComposedChart data={rows} margin={{ top: 6, right: 8, bottom: 0, left: 0 }} accessibilityLayer={false}>
              <CartesianGrid vertical={false} stroke="var(--border)" strokeOpacity={0.6} />
              <XAxis dataKey="index" type="number" domain={['dataMin', 'dataMax']} tick={TICK} tickLine={false} axisLine={false} minTickGap={40}
                allowDecimals={false}
                tickFormatter={(index: number) => history.days[index]
                  ? date(history.days[index], long ? { month: 'short', year: '2-digit' } : undefined) : ''} />
              <YAxis domain={[low - pad, high + pad]} width={72} tick={TICK} tickLine={false} axisLine={false} tickCount={4}
                tickFormatter={(value: number) => money(value, currency)} />
              {single && <ReferenceLine y={single.first} stroke="var(--muted-foreground)" strokeDasharray="3 3" />}
              <Tooltip cursor={{ stroke: 'var(--border)' }} content={({ active, payload }) => {
                const row = payload?.[0]?.payload as (typeof rows)[number] | undefined
                if (!active || !row) return null
                return (
                  <div className="space-y-0.5 rounded-lg border border-border bg-card px-2.5 py-1.5 text-xs tabular-nums shadow-md">
                    <p className="text-muted-foreground">{full(row.day)}</p>
                    {shown.map((one) => {
                      const point = one.points[row.index]
                      return point && (
                        <p key={one.market} className="flex items-center gap-1.5">
                          <MarketDot market={one.market} />{one.name} {money(point.price, currency)}
                          {point.seenOn && <span className="text-muted-foreground">({date(point.seenOn)})</span>}
                        </p>
                      )
                    })}
                    {paid.filter((mark) => mark.index === row.index).map((mark, index) => (
                      <p key={index} className="flex items-center gap-1.5">
                        <span className="size-2.5 rounded-full border-2 border-foreground" />
                        {t('marketPrices.paid')}: {money(mark.paid.price, mark.paid.currency)} · {mark.paid.shop}
                      </p>
                    ))}
                  </div>
                )
              }} />
              {single
                ? <Area type="monotone" dataKey={single.market} stroke={color} strokeWidth={1.5} fill={color} fillOpacity={0.12}
                    baseValue={low - pad} activeDot={{ r: 4 }} isAnimationActive={false} />
                : shown.map((one) => (
                  <Line key={one.market} type="monotone" dataKey={one.market} stroke={marketColor(one.market)} strokeWidth={2}
                    // A supermarket just found has no line yet, only its day.
                    dot={one.points.filter(Boolean).length < 2 && { r: 3, fill: marketColor(one.market) }} activeDot={{ r: 4 }} isAnimationActive={false} />
                ))}
              <Line dataKey="paid" stroke="none" isAnimationActive={false} activeDot={false}
                dot={{ r: 5, fill: 'var(--card)', stroke: 'var(--foreground)', strokeWidth: 2 }} />
            </ComposedChart>
          </ResponsiveContainer>
        </div>
      </figure>
      <p className="text-xs text-muted-foreground">{t('marketPrices.keepsLast')}</p>
      <div className="overflow-x-auto rounded-lg border">
        <table className="w-full min-w-[30rem] text-sm">
          <thead>
            <tr className="text-xs text-muted-foreground">
              <th scope="col" className="px-4 py-2 text-start font-medium">{t('marketPrices.market')}</th>
              {['lastPrice', 'lowest', 'average', 'highest'].map((column) => (
                <th key={column} scope="col" className="px-4 py-2 text-end font-medium">{t(`marketPrices.${column}`)}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {shown.map((one) => (
              <tr key={one.market} className="border-t">
                <th scope="row" className="px-4 py-3 text-start font-medium">
                  <span className="flex items-center gap-2"><MarketDot market={one.market} />{one.name}</span>
                </th>
                <td className={cn(CELL, 'font-semibold')}>{money(one.last, currency)}</td>
                <td className={CELL}>{money(one.lowest, currency)}</td>
                <td className={CELL}>{money(one.average, currency)}</td>
                <td className={CELL}>{money(one.highest, currency)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <SeenPrices periods={product.periods.filter((one) => only === null || one.market === only)} currency={currency} />
    </section>
  )
}

/** Every price seen and its days, the latest first, each with its flyer. */
function SeenPrices({ periods, currency }: { periods: Period[]; currency: string }) {
  const { t, money, date } = useMarketText()
  const [open, setOpen] = useState(false)
  const day = (iso: string) => date(iso, { day: '2-digit', month: '2-digit', year: '2-digit' })
  return (
    <details className="group" onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary className="flex min-h-11 cursor-pointer list-none items-center justify-between gap-3 rounded-sm text-sm font-medium focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none sm:min-h-8 [&::-webkit-details-marker]:hidden">
        {t('marketPrices.seen', { number: periods.length })}
        <ChevronDown size={16} className="shrink-0 transition-transform group-open:rotate-180" aria-hidden="true" />
      </summary>
      {open && (
        <ul className="divide-y">
          {[...periods].reverse().map((period, index) => (
            <li key={index} className="flex flex-wrap items-center gap-x-3 py-1 text-sm">
              <MarketDot market={period.market} />
              <span className="min-w-0 flex-1">
                {period.market_name}
                <span className="block text-xs text-muted-foreground">
                  {period.first_seen_on === period.last_seen_on ? day(period.last_seen_on) : `${day(period.first_seen_on)} – ${day(period.last_seen_on)}`}
                  {period.club && ` · ${t('marketPrices.club')}`}
                </span>
              </span>
              <FlyerAnchor price={period} />
              <span className="min-w-20 text-end font-medium tabular-nums">
                {money(period.price, currency)}{period.unit === 'KG' && '/kg'}
              </span>
            </li>
          ))}
        </ul>
      )}
    </details>
  )
}
