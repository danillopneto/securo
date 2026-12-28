import { Fragment, lazy, Suspense, useId, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { ChevronDown, ChevronRight } from 'lucide-react'

import { LoadingNotice } from '@/components/loading-notice'
import { BondMark, ChangeBadge } from '@/components/market-marks'
import { Skeleton } from '@/components/ui/skeleton'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { useDateLocale, useDisplayLocale } from '@/hooks/use-display-locale'
import { formatCurrency } from '@/lib/format'
import { fetchTreasury, formatBondRate, formatPoints, formatRate, type TreasuryBond } from '@/lib/market-watch'
import { toNumber } from '@/lib/stock-market'

// The chart library only loads with the first bond opened.
const SymbolChart = lazy(() => import('@/components/symbol-chart'))

const REFRESH_MS = 5 * 60 * 1000
// The Treasury's site is empty for some seconds now and then.
const EMPTY_REFRESH_MS = 30 * 1000

/** The Brazilian Treasury bonds on sale now and their rates (ADR F0028). The
 * list is the Treasury's: a bond it stops selling leaves on its own. */
export function TreasuryTable() {
  const { t } = useTranslation()
  const dateLocale = useDateLocale()
  const [open, setOpen] = useState<string | null>(null)
  const { data, isPending } = useQuery({
    queryKey: ['stock-market', 'treasury'],
    queryFn: fetchTreasury,
    staleTime: REFRESH_MS,
    refetchInterval: ({ state }) => (state.data?.bonds.length ? REFRESH_MS : EMPTY_REFRESH_MS),
  })

  // The first read of the day brings the bonds' whole history from the Treasury.
  if (isPending) {
    return (
      <LoadingNotice message={t('stockMarket.loadingTreasury')}>
        <Skeleton className="h-64 w-full rounded-xl" />
      </LoadingNotice>
    )
  }
  const bonds = data?.bonds ?? []
  const title = t('stockMarket.treasury')
  const pricedAt = bonds.reduce((latest, bond) => (bond.priced_at > latest ? bond.priced_at : latest), '')
  return (
    <section className="@container min-w-0 overflow-hidden rounded-xl border border-border bg-card shadow-sm">
      {bonds.length === 0 ? (
        <div className="p-4 text-sm">
          <h2 className="font-semibold">{title}</h2>
          <p className="mt-1 text-muted-foreground">{t('stockMarket.treasuryUnavailable')}</p>
        </div>
      ) : (
        <>
          <Table aria-label={title}>
            <TableHeader>
              <TableRow className="bg-muted/40 hover:bg-muted/40">
                <TableHead className="ps-4 text-sm font-semibold">{title}</TableHead>
                <TableHead className="text-end text-xs text-muted-foreground">{t('stockMarket.colRate')}</TableHead>
                <TableHead className="text-end text-xs text-muted-foreground">{t('stockMarket.colDayChange')}</TableHead>
                <TableHead className="text-end text-xs text-muted-foreground">{t('stockMarket.colYtd')}</TableHead>
                <TableHead className="text-end text-xs text-muted-foreground">{t('stockMarket.colPrice')}</TableHead>
                <TableHead className="pe-4 text-end text-xs text-muted-foreground">{t('stockMarket.colMaturity')}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {bonds.map((bond) => (
                <BondRow
                  key={bond.symbol}
                  bond={bond}
                  open={open === bond.symbol}
                  onToggle={() => setOpen(open === bond.symbol ? null : bond.symbol)}
                />
              ))}
            </TableBody>
          </Table>
          <p className="border-t border-border px-4 py-2 text-xs text-muted-foreground">
            {t('stockMarket.treasuryNote', {
              time: new Date(pricedAt).toLocaleString(dateLocale, { dateStyle: 'short', timeStyle: 'short' }),
            })}
          </p>
        </>
      )}
    </section>
  )
}

function BondRow({ bond, open, onToggle }: { bond: TreasuryBond; open: boolean; onToggle: () => void }) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const dateLocale = useDateLocale()
  const detailId = useId()
  const Chevron = open ? ChevronDown : ChevronRight
  return (
    <Fragment>
      <TableRow className="cursor-pointer tabular-nums" onClick={onToggle}>
        {/* On a phone the name wraps, so the rate is on screen without scrolling. */}
        <TableCell className="ps-4 max-sm:whitespace-normal">
          <div className="flex items-center gap-2">
            <button
              type="button"
              aria-expanded={open}
              aria-controls={open ? detailId : undefined}
              aria-label={t('stockMarket.showRates', { name: bond.name })}
              // The row toggles too; without this one click would do it twice.
              onClick={(event) => { event.stopPropagation(); onToggle() }}
              className="cursor-pointer rounded-md p-0.5 text-muted-foreground transition-colors hover:bg-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              <Chevron size={15} aria-hidden="true" className="rtl:data-[closed=true]:rotate-180" data-closed={!open} />
            </button>
            <BondMark indexer={bond.indexer} />
            <span className="font-semibold">{bond.name}</span>
          </div>
        </TableCell>
        <TableCell className="whitespace-nowrap text-end font-semibold">{formatBondRate(bond, locale)}</TableCell>
        {/* Not green and red: a rate going up is good for who buys and bad for who holds. */}
        {[toNumber(bond.day_change), toNumber(bond.ytd_change)].map((change, index) => (
          <TableCell key={index} className="text-end">
            <ChangeBadge value={change} isRate>
              {t('stockMarket.ratePoints', { points: formatPoints(change ?? 0, locale) })}
            </ChangeBadge>
          </TableCell>
        ))}
        <TableCell className="text-end">{formatCurrency(Number(bond.price), 'BRL', locale)}</TableCell>
        <TableCell className="pe-4 text-end">{new Date(`${bond.maturity}T12:00:00`).toLocaleDateString(dateLocale)}</TableCell>
      </TableRow>
      {open && (
        <TableRow id={detailId} className="hover:bg-transparent">
          <TableCell colSpan={6} className="bg-muted/20 p-0">
            <div className="sticky start-0 w-[100cqw] max-w-full p-4">
              <Suspense fallback={<Skeleton className="h-52 w-full rounded-lg" />}>
                <SymbolChart symbol={bond.symbol} name={bond.name} isRate format={(value) => formatRate(value, locale)} />
              </Suspense>
            </div>
          </TableCell>
        </TableRow>
      )}
    </Fragment>
  )
}
