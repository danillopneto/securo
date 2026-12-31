// What the payouts page's charts say on hover: a total and each asset's part of it.
import { useTranslation } from 'react-i18next'

import { useMediaQuery } from '@/hooks/use-media-query'
import type { AssetReceived } from '@/lib/payouts'
import { cn } from '@/lib/utils'

/** What one column holds. A phone has no room for a second, so there the rest is one line. */
const ONE_COLUMN = 12
/** More than these and the box would be taller than the screen; the rest is one line. */
const MAX_ROWS = 30

export function PayoutTooltipBody({ title, total, parts, colorOf, money, narrow = false }: {
  title: string
  total: number
  /** Largest first. */
  parts: AssetReceived[]
  colorOf: (code: string) => string
  money: (value: number) => string
  /** A chart with no room for a second column: every row goes in one. */
  narrow?: boolean
}) {
  const { t } = useTranslation()
  const most = useMediaQuery('(max-width: 639px)') ? ONE_COLUMN : MAX_ROWS
  const named = parts.length > most ? parts.slice(0, most - 1) : parts
  const rest = parts.slice(named.length)
  const rows = named.map(({ key, value }) => ({ key, name: key, value, color: colorOf(key) }))
  if (rest.length > 0) {
    rows.push({
      key: '\0rest', name: `${t('reports.other')} (${rest.length})`, color: 'var(--chart-muted)',
      value: rest.reduce((sum, { value }) => sum + Math.round(value * 100), 0) / 100,
    })
  }
  return (
    <div className="text-xs">
      <p className="mb-1 flex justify-between gap-4 font-medium">
        <span>{title}</span>
        <span className="tabular-nums">{money(total)}</span>
      </p>
      <ul className={cn(rows.length > ONE_COLUMN && !narrow && 'columns-2 gap-4')}>
        {rows.map((row) => (
          <li key={row.key} className="flex break-inside-avoid items-center gap-2">
            <span aria-hidden="true" className="size-2 shrink-0 rounded-full" style={{ backgroundColor: row.color }} />
            <span className="max-w-32 flex-1 truncate whitespace-nowrap">{row.name}</span>
            <span className="ms-auto whitespace-nowrap ps-2 tabular-nums">{money(row.value)}</span>
          </li>
        ))}
      </ul>
    </div>
  )
}
