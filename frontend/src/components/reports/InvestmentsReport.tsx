import { lazy, Suspense, useCallback, useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'

import { StockFilterBar } from '@/components/stock-filter-bar'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { useCollectionFilter } from '@/contexts/collection-filter-context'
import { fetchInvestments, investmentClassName, investmentTypeName } from '@/lib/investments'
import type { StockChartView } from '@/lib/stock-charts'
import { currentStockFilter, filterStocks, NO_STOCK_FILTER, type StockFilter } from '@/lib/stock-market'

const StockCharts = lazy(() => import('@/components/stock-charts'))

// As on the stock market page, whose quotes it shows.
const REFRESH_MS = 5 * 60 * 1000

/** Every investment as it stands today: where the money is and what it earned (ADR F0011). */
export function InvestmentsReport() {
  const { t } = useTranslation()
  const { activeWalletIds } = useCollectionFilter()
  const [chosenFilter, setFilter] = useState<StockFilter>(NO_STOCK_FILTER)
  const [view, setView] = useState<StockChartView>({ group: 'class', unit: 'amount', measure: 'profit' })

  const { data, isPending, isError, refetch } = useQuery({
    queryKey: ['investments'],
    queryFn: fetchInvestments,
    staleTime: 0,
    refetchInterval: REFRESH_MS,
  })

  // The active collection narrows the report to its wallets, as on the assets page.
  const positions = useMemo(() => {
    const all = data?.positions ?? []
    if (!activeWalletIds) return all
    return all.filter((position) => position.group_id && activeWalletIds.includes(position.group_id))
  }, [data, activeWalletIds])
  const typeName = useCallback((type: string) => investmentTypeName(t, type), [t])
  const nameOfClass = useCallback((assetClass: string) => investmentClassName(t, assetClass), [t])
  const filter = useMemo(() => currentStockFilter(positions, chosenFilter), [positions, chosenFilter])
  const shown = useMemo(() => filterStocks(positions, filter), [positions, filter])

  if (isPending) {
    return <Skeleton role="status" aria-label={t('common.loading')} className="h-96 w-full rounded-xl" />
  }
  if (isError && !data) {
    return (
      <div role="alert" className="flex flex-col items-center gap-3 rounded-xl border border-border bg-card p-8 text-center text-sm">
        <span>{t('investments.loadError')}</span>
        <Button variant="outline" size="sm" onClick={() => void refetch()}>{t('common.retry')}</Button>
      </div>
    )
  }
  if (positions.length === 0) {
    return (
      <div className="flex flex-col items-center gap-3 rounded-xl border border-border bg-card p-8 text-center text-sm">
        <span className="text-muted-foreground">{t('investments.empty')}</span>
        <Button asChild variant="outline" size="sm"><Link to="/assets">{t('stockMarket.openAssets')}</Link></Button>
      </div>
    )
  }
  return (
    <div>
      <StockFilterBar
        positions={positions}
        shownCount={shown.length}
        filter={filter}
        onChange={setFilter}
        typeName={typeName}
        nameOfClass={nameOfClass}
      />
      {shown.length === 0 ? (
        <p className="rounded-xl border border-border bg-card p-8 text-center text-sm text-muted-foreground">{t('stockMarket.noMatch')}</p>
      ) : (
        <Suspense fallback={<Skeleton className="h-96 w-full rounded-xl" />}>
          <StockCharts
            positions={positions}
            shown={shown}
            primary={data.primary_currency}
            view={view}
            onViewChange={setView}
            typeName={typeName}
            nameOfClass={nameOfClass}
          />
          <p className="mt-2 text-xs text-muted-foreground">{t(view.measure === 'profit' ? 'investments.profitNote' : 'stockMarket.withPayoutsHint')}</p>
        </Suspense>
      )}
    </div>
  )
}
