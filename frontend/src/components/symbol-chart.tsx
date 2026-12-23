import { useState } from 'react'
import { useTranslation } from 'react-i18next'

import { HistoryChart } from '@/components/history-chart'
import IntradayChart from '@/components/intraday-chart'
import { CHART_RANGES, RANGE_LABEL_KEYS, RATE_RANGES, type ChartRange } from '@/lib/market-watch'
import { cn } from '@/lib/utils'

const HEIGHT = 160
// The caption's line above the plot, kept while a period loads or has nothing.
const CAPTION = 20

/** A symbol's chart and how far back it goes, from its last trading day to
 * everything there is (ADR F0028). Each period is asked when it is chosen. */
export default function SymbolChart({ symbol, name, format, isRate = false }: {
  symbol: string
  name: string
  /** How a value reads: money, points, a rate. */
  format: (value: number) => string
  /** A Treasury bond's rate: one a day, moving in percentage points. */
  isRate?: boolean
}) {
  const { t } = useTranslation()
  const [range, setRange] = useState<ChartRange>(isRate ? '1m' : '1d')
  return (
    <div className="space-y-3">
      <div
        role="group"
        aria-label={t('stockMarket.chartPeriod', { name })}
        className="flex flex-wrap gap-1 sm:w-fit"
      >
        {(isRate ? RATE_RANGES : CHART_RANGES).map((item) => (
          <button
            key={item}
            type="button"
            aria-pressed={range === item}
            onClick={() => setRange(item)}
            className={cn(
              'min-h-11 grow basis-[calc(25%-0.25rem)] cursor-pointer whitespace-nowrap rounded-md px-3 text-xs font-semibold transition-colors',
              'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring sm:min-h-8 sm:grow-0 sm:basis-auto',
              range === item
                ? 'bg-primary text-primary-foreground'
                : 'text-muted-foreground hover:bg-muted hover:text-foreground',
            )}
          >
            {t(RANGE_LABEL_KEYS[item])}
          </button>
        ))}
      </div>
      <div style={{ minHeight: HEIGHT + CAPTION }}>
        {range === '1d'
          ? <IntradayChart symbol={symbol} format={format} height={HEIGHT} />
          : <HistoryChart symbol={symbol} range={range} format={format} isRate={isRate} height={HEIGHT} />}
      </div>
    </div>
  )
}
