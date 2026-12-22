import { Area, AreaChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'

export interface PlotPoint {
  /** Where it sits: a time, or a place in the row when the gaps between days are left out. */
  x: number
  value: number
}

/** A line of prices or rates against the value it is measured from. The caption
 * beside it says the same in text, so it is hidden from a screen reader. */
export function PricePlot({ points, baseline, color, height, ticks, formatX, formatTip, formatValue }: {
  points: PlotPoint[]
  baseline: number | null
  color: string
  height: number
  ticks?: number[]
  formatX: (x: number) => string
  formatTip: (x: number) => string
  formatValue: (value: number) => string
}) {
  const values = points.map((point) => point.value)
  const low = Math.min(...values, baseline ?? Infinity)
  const high = Math.max(...values, baseline ?? -Infinity)
  const pad = (high - low) * 0.08 || Math.abs(high) * 0.001 || 0.01
  return (
    <div aria-hidden="true" dir="ltr" style={{ height }}>
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={points} margin={{ top: 4, right: 8, bottom: 0, left: 0 }} accessibilityLayer={false}>
          <XAxis
            dataKey="x" type="number" scale={ticks ? 'linear' : 'time'} domain={['dataMin', 'dataMax']} ticks={ticks}
            tickFormatter={formatX} tick={{ fontSize: 11, fill: 'var(--muted-foreground)' }}
            tickLine={false} axisLine={false} minTickGap={40}
          />
          <YAxis
            domain={[low - pad, high + pad]} width={72} tickFormatter={formatValue}
            tick={{ fontSize: 11, fill: 'var(--muted-foreground)' }} tickLine={false} axisLine={false} tickCount={4}
          />
          {baseline != null && (
            <ReferenceLine y={baseline} stroke="var(--muted-foreground)" strokeDasharray="3 3" />
          )}
          <Tooltip
            cursor={{ stroke: 'var(--border)' }}
            content={({ active, payload }) => {
              const point = payload?.[0]?.payload as PlotPoint | undefined
              if (!active || !point) return null
              return (
                <div className="rounded-lg border border-border bg-card px-2.5 py-1.5 text-xs tabular-nums shadow-md">
                  {formatTip(point.x)} · {formatValue(point.value)}
                </div>
              )
            }}
          />
          <Area
            type="monotone" dataKey="value" stroke={color} strokeWidth={1.5}
            fill={color} fillOpacity={0.12} isAnimationActive={false}
          />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  )
}
