import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'

import { LoadingNotice } from '@/components/loading-notice'
import { PricePlot } from '@/components/price-plot'
import { useDateLocale, useDisplayLocale } from '@/hooks/use-display-locale'
import { fetchHistory, formatPoints, rateToneOf, type ChartRange } from '@/lib/market-watch'
import { formatPercent, toneOf } from '@/lib/stock-market'
import { cn } from '@/lib/utils'

const STALE_MS = 5 * 60 * 1000
const DAY_MS = 24 * 60 * 60 * 1000
// Past this a tick says the month and the year; under it, the day.
const LONG_SPAN_DAYS = 200

/**
 * A symbol over a period, against where the period started (ADR F0028). A rate
 * moves in percentage points, in blue and orange instead of the colours of gain
 * and loss: a bond's rate going up is good for who buys and bad for who holds.
 */
export function HistoryChart({ symbol, range, format, isRate = false, height }: {
  symbol: string
  range: ChartRange
  format: (value: number) => string
  isRate?: boolean
  height: number
}) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const dateLocale = useDateLocale()
  const { data, isPending, isError } = useQuery({
    queryKey: ['stock-market', 'history', symbol, range],
    queryFn: () => fetchHistory(symbol, range),
    staleTime: STALE_MS,
  })

  if (isPending) {
    return (
      <LoadingNotice
        message={t('common.loadingOnline')} style={{ height }}
        className="flex items-center justify-center rounded-lg border border-border p-4"
      />
    )
  }
  const points = (data?.points ?? []).map((point) => ({ at: Date.parse(point.at), value: Number(point.price) }))
  if (isError || points.length < 2) {
    return <p className="py-6 text-center text-xs text-muted-foreground">{t('stockMarket.noHistory')}</p>
  }

  const first = points[0]
  const last = points[points.length - 1]
  const baseline = data?.baseline != null ? Number(data.baseline) : first.value
  const move = last.value - baseline
  const percent = baseline > 0 ? (move / baseline) * 100 : null
  const color = isRate ? 'var(--primary)' : move >= 0 ? 'var(--chart-income)' : 'var(--chart-expense)'

  const text = (at: number, options: Intl.DateTimeFormatOptions) => new Date(at).toLocaleString(dateLocale, options)
  const fullDate = (at: number) => text(at, { day: '2-digit', month: 'short', year: 'numeric' })
  const withTime = data?.step === '30m'
  const isLong = last.at - first.at > LONG_SPAN_DAYS * DAY_MS
  const shortDate = (at: number) => text(at, isLong ? { month: 'short', year: '2-digit' } : { day: '2-digit', month: '2-digit' })
  // Half hours are drawn one after the other: on a real time axis the nights
  // and the weekend would take most of the chart. A tick opens each day.
  const ticks = withTime
    ? points.flatMap((point, i) => (i === 0 || shortDate(point.at) !== shortDate(points[i - 1].at) ? [i] : []))
    : undefined
  const atOf = (x: number) => (withTime ? points[Math.round(x)]?.at ?? last.at : x)

  return (
    <figure className="m-0">
      <figcaption className="mb-1 flex flex-wrap items-baseline gap-x-3 text-xs text-muted-foreground">
        <span>{t('stockMarket.since', { date: fullDate(data?.baseline_on ? Date.parse(`${data.baseline_on}T12:00:00Z`) : first.at) })}</span>
        <span className={cn('font-medium tabular-nums', isRate ? rateToneOf(move) : toneOf(percent))}>
          {format(last.value)}{' '}
          {isRate
            ? t('stockMarket.ratePoints', { points: formatPoints(move, locale) })
            : `${formatPercent(percent, locale)} ${move > 0 ? '+' : ''}${format(move)}`}
        </span>
        <span className="tabular-nums">{t('stockMarket.startedAt', { price: format(baseline) })}</span>
      </figcaption>
      <PricePlot
        points={points.map((point, i) => ({ x: withTime ? i : point.at, value: point.value }))}
        baseline={baseline} color={color} height={height} ticks={ticks}
        formatX={(x) => shortDate(atOf(x))}
        formatTip={(x) => (withTime
          ? text(atOf(x), { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })
          : fullDate(x))}
        formatValue={format}
      />
    </figure>
  )
}
