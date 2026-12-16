import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { useTranslation } from 'react-i18next'

import { useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { formatCompactCurrency, formatCurrency } from '@/lib/format'
import type { PayoutBucket } from '@/lib/payouts'

/** What was received each day, week, month or year. A click on a bar picks it. */
export default function PayoutChart({ buckets, currency, selected, onSelect, tickOf, nameOf }: {
  buckets: PayoutBucket[]
  currency: string
  /** The first day of the picked one. */
  selected: string | null
  onSelect: (from: string) => void
  /** A bar's short name for the axis, by its first day. */
  tickOf: (from: string) => string
  nameOf: (bucket: PayoutBucket) => string
}) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const { mask } = usePrivacyMode()

  return (
    <div className="h-56" role="img" aria-label={t('payouts.received')}>
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={buckets} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
          <CartesianGrid vertical={false} strokeDasharray="3 3" className="stroke-border" />
          <XAxis
            dataKey="from" tickFormatter={tickOf} tickLine={false} axisLine={false}
            fontSize={12} minTickGap={12}
          />
          <YAxis
            tickLine={false} axisLine={false} fontSize={12} width={72}
            tickFormatter={(value: number) => mask(formatCompactCurrency(value, currency, locale))}
          />
          <Tooltip
            cursor={{ fillOpacity: 0.08 }}
            content={({ active, payload }) => {
              const bucket = payload?.[0]?.payload as PayoutBucket | undefined
              if (!active || !bucket) return null
              return (
                <div className="rounded-lg border border-border bg-popover px-3 py-2 text-xs text-popover-foreground shadow-md">
                  <p className="text-muted-foreground">{nameOf(bucket)}</p>
                  <p className="font-semibold tabular-nums">{mask(formatCurrency(bucket.total, currency, locale))}</p>
                </div>
              )
            }}
          />
          <Bar
            dataKey="total" radius={[4, 4, 0, 0]} maxBarSize={48} isAnimationActive={false}
            className="cursor-pointer"
            onClick={(entry: { payload?: PayoutBucket }) => entry.payload && onSelect(entry.payload.from)}
          >
            {buckets.map(({ from }) => (
              <Cell key={from} fill="var(--primary)" fillOpacity={selected && selected !== from ? 0.35 : 1} />
            ))}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  )
}
