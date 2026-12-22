import { Fragment, lazy, Suspense, useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ChevronDown, ChevronRight } from 'lucide-react'

import { Skeleton } from '@/components/ui/skeleton'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { useDisplayLocale } from '@/hooks/use-display-locale'
import { formatMarketPrice, marketNameKey, type MarketItem } from '@/lib/market-watch'
import { formatPercent, toneOf, toNumber } from '@/lib/stock-market'
import { cn } from '@/lib/utils'

// The chart library only loads with the first day opened.
const SymbolChart = lazy(() => import('@/components/symbol-chart'))

/** Indices and currencies with the day's and the year's change (ADR F0021). */
export function MarketWatch({ items }: { items: MarketItem[] }) {
  const { t } = useTranslation()
  const [open, setOpen] = useState<string | null>(null)
  const sections = [
    { kind: 'index' as const, title: t('stockMarket.indices') },
    { kind: 'currency' as const, title: t('stockMarket.currencies') },
  ]
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      {sections.map(({ kind, title }) => (
        <section key={kind} className="@container min-w-0 overflow-hidden rounded-xl border border-border bg-card shadow-sm">
          <Table aria-label={title}>
            <TableHeader>
              <TableRow className="hover:bg-transparent">
                <TableHead className="ps-4 text-xs text-muted-foreground">{title}</TableHead>
                <TableHead className="text-end text-xs text-muted-foreground">{t('stockMarket.colLast')}</TableHead>
                <TableHead className="text-end text-xs text-muted-foreground">{t('stockMarket.colDayChange')}</TableHead>
                <TableHead className="pe-4 text-end text-xs text-muted-foreground">{t('stockMarket.colYtd')}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {items.filter((item) => item.kind === kind).map((item) => (
                <MarketRow
                  key={item.key}
                  item={item}
                  open={open === item.key}
                  onToggle={() => setOpen(open === item.key ? null : item.key)}
                />
              ))}
            </TableBody>
          </Table>
        </section>
      ))}
    </div>
  )
}

function MarketRow({ item, open, onToggle }: { item: MarketItem; open: boolean; onToggle: () => void }) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const detailId = useId()
  const name = t(marketNameKey(item.key))
  const day = toNumber(item.day_change_pct)
  const year = toNumber(item.ytd_pct)
  const price = toNumber(item.price)
  const format = (value: number) => formatMarketPrice(item, value, locale)
  const Chevron = open ? ChevronDown : ChevronRight
  return (
    <Fragment>
      <TableRow className="cursor-pointer tabular-nums" onClick={onToggle}>
        <TableCell className="ps-4">
          <div className="flex items-center gap-2">
            <button
              type="button"
              aria-expanded={open}
              aria-controls={open ? detailId : undefined}
              aria-label={t('stockMarket.showIntraday', { name })}
              // The row toggles too; without this one click would do it twice.
              onClick={(event) => { event.stopPropagation(); onToggle() }}
              className="cursor-pointer rounded-md p-0.5 text-muted-foreground transition-colors hover:bg-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              <Chevron size={15} aria-hidden="true" className="rtl:data-[closed=true]:rotate-180" data-closed={!open} />
            </button>
            <span className="font-semibold">{name}</span>
          </div>
        </TableCell>
        <TableCell className="text-end">{price == null ? '—' : format(price)}</TableCell>
        <TableCell className={cn('text-end font-medium', toneOf(day))}>{formatPercent(day, locale)}</TableCell>
        <TableCell className={cn('pe-4 text-end font-medium', toneOf(year))}>{formatPercent(year, locale)}</TableCell>
      </TableRow>
      {open && (
        <TableRow id={detailId} className="hover:bg-transparent">
          <TableCell colSpan={4} className="bg-muted/20 p-0">
            <div className="sticky start-0 w-[100cqw] max-w-full p-4">
              <Suspense fallback={<Skeleton className="h-52 w-full rounded-lg" />}>
                <SymbolChart symbol={item.symbol} name={name} format={format} />
              </Suspense>
            </div>
          </TableCell>
        </TableRow>
      )}
    </Fragment>
  )
}
