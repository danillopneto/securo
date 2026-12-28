import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'

import { LoadingNotice } from '@/components/loading-notice'
import { PricePlot } from '@/components/price-plot'
import { useDateLocale, useDisplayLocale } from '@/hooks/use-display-locale'
import { fetchIntraday } from '@/lib/market-watch'
import { formatPercent, toneOf } from '@/lib/stock-market'
import { cn } from '@/lib/utils'

// The server keeps a day's bars for 15 minutes; asking sooner shows nothing new.
const REFRESH_MS = 5 * 60 * 1000

/**
 * A symbol's last trading day in five-minute steps, against the close before
 * it (ADR F0021). Loaded only when it is drawn: a row opened, an item chosen.
 */
export default function IntradayChart({ symbol, format, height = 160 }: {
  symbol: string
  /** How a price reads: money, points, a rate. */
  format: (value: number) => string
  height?: number
}) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const dateLocale = useDateLocale()
  const { data, isPending, isError } = useQuery({
    queryKey: ['stock-market', 'intraday', symbol],
    queryFn: () => fetchIntraday(symbol),
    staleTime: REFRESH_MS,
    refetchInterval: REFRESH_MS,
  })

  if (isPending) {
    return (
      <LoadingNotice
        message={t('common.loadingOnline')} style={{ height }}
        className="flex items-center justify-center rounded-lg border border-border p-4"
      />
    )
  }
  const points = (data?.points ?? []).map((point) => ({ at: Date.parse(point.at), price: Number(point.price) }))
  if (isError || points.length < 2) {
    return <p className="py-6 text-center text-xs text-muted-foreground">{t('stockMarket.noIntraday')}</p>
  }

  const previous = data?.previous_close != null ? Number(data.previous_close) : null
  const last = points[points.length - 1].price
  const change = previous ? ((last - previous) / previous) * 100 : null
  const rising = previous == null ? last >= points[0].price : last >= previous
  const color = rising ? 'var(--chart-income)' : 'var(--chart-expense)'
  const time = (at: number) => new Date(at).toLocaleTimeString(dateLocale, { hour: '2-digit', minute: '2-digit' })
  const day = data?.day
    ? new Date(`${data.day}T12:00:00`).toLocaleDateString(dateLocale, { weekday: 'short', day: '2-digit', month: '2-digit' })
    : ''

  return (
    <figure className="m-0">
      <figcaption className="mb-1 flex flex-wrap items-baseline gap-x-3 text-xs text-muted-foreground">
        <span>{t('stockMarket.intradayOf', { day })}</span>
        {/* The price takes the colour of its move, and the move reads in money too. */}
        <span className={cn('font-medium tabular-nums', toneOf(change))}>
          {format(last)} {formatPercent(change, locale)}
          {previous != null && ` ${last > previous ? '+' : ''}${format(last - previous)}`}
        </span>
        {previous != null && (
          <span className="tabular-nums">{t('stockMarket.previousClose', { price: format(previous) })}</span>
        )}
      </figcaption>
      <PricePlot
        points={points.map(({ at, price }) => ({ x: at, value: price }))}
        baseline={previous} color={color} height={height}
        formatX={time} formatTip={time} formatValue={format}
      />
    </figure>
  )
}
