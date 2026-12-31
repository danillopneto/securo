import { Bar, BarChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { useTranslation } from 'react-i18next'

import { PayoutTooltipBody } from '@/components/payout-tooltip'
import { useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { formatCompactCurrency, formatCurrency } from '@/lib/format'
import type { PayoutBucket } from '@/lib/payouts'

const TICK = { fontSize: 10, fill: 'var(--muted-foreground)' }

/** What was received each day, week, month or year, one colour per asset, drawn
 * as the Assets page's income tab does. A click on a bar picks it. */
export default function PayoutChart({ buckets, currency, selected, onSelect, tickOf, nameOf, colorOf }: {
  buckets: PayoutBucket[]
  currency: string
  /** The first day of the picked one. */
  selected: string | null
  onSelect: (from: string) => void
  /** A bar's short name for the axis, by its first day. */
  tickOf: (from: string) => string
  nameOf: (bucket: PayoutBucket) => string
  /** The asset's colour, the same one it has in the By asset tab. */
  colorOf: (code: string) => string
}) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const { mask, privacyMode } = usePrivacyMode()
  const money = (value: number) => mask(formatCurrency(value, currency, locale))

  // The largest of the whole period at the bottom of every bar, so a colour keeps its place.
  const totals = new Map<string, number>()
  for (const { assets } of buckets) {
    for (const { key, value } of assets) totals.set(key, (totals.get(key) ?? 0) + value)
  }
  const codes = [...totals].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])).map(([code]) => code)
  const rows = buckets.map((bucket) => ({
    bucket,
    from: bucket.from,
    paid: new Map(bucket.assets.map(({ key, value }) => [key, value])),
    // Each bar's rectangle takes it from its row.
    fillOpacity: selected && selected !== bucket.from ? 0.35 : 1,
  }))
  type Row = (typeof rows)[number]

  return (
    <div className="h-70" role="img" aria-label={t('payouts.received')}>
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={rows} margin={{ top: 8, right: 16, bottom: 0, left: 0 }}>
          <XAxis dataKey="from" tickFormatter={tickOf} tickLine={false} axisLine={false} tick={TICK} minTickGap={12} />
          <YAxis
            tickLine={false} axisLine={false} tick={TICK} width={64} tickCount={5}
            tickFormatter={(value: number) => {
              if (privacyMode) return ''
              return value === 0 ? '0' : formatCompactCurrency(value, currency, locale)
            }}
          />
          <Tooltip
            cursor={{ fill: 'var(--muted)', stroke: 'none' }}
            wrapperStyle={{ zIndex: 10 }}
            content={({ active, payload }) => {
              const bucket = (payload?.[0]?.payload as Row | undefined)?.bucket
              if (!active || !bucket || bucket.assets.length === 0) return null
              return (
                <div className="rounded-xl border border-border bg-card px-3 py-2 text-foreground shadow-md">
                  <PayoutTooltipBody title={nameOf(bucket)} total={bucket.total} parts={bucket.assets} colorOf={colorOf} money={money} />
                </div>
              )
            }}
          />
          {codes.map((code) => (
            <Bar
              key={code}
              name={code}
              dataKey={(row: Row) => row.paid.get(code) ?? 0}
              stackId="received"
              fill={colorOf(code)}
              maxBarSize={32}
              isAnimationActive={false}
              className="cursor-pointer"
              onClick={(entry: { payload?: Row }) => entry.payload && onSelect(entry.payload.from)}
            />
          ))}
        </BarChart>
      </ResponsiveContainer>
    </div>
  )
}
