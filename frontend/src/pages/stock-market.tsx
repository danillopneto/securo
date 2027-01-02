import { Fragment, lazy, Suspense, useCallback, useId, useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { ArrowDown, ArrowRight, ArrowUp, ChartCandlestick, ChevronDown, ChevronRight, HandCoins } from 'lucide-react'

import { PageHeader } from '@/components/page-header'
import { ChangeBadge } from '@/components/market-marks'
import { MarketClosedNotice } from '@/components/market-closed-notice'
import { MarketWatch } from '@/components/market-watch'
import { TreasuryTable } from '@/components/treasury-table'
import { StockFilterBar } from '@/components/stock-filter-bar'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { LoadingNotice } from '@/components/loading-notice'
import { Skeleton } from '@/components/ui/skeleton'
import {
  Table, TableBody, TableCell, TableFooter, TableHead, TableHeader, TableRow,
} from '@/components/ui/table'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Hint } from '@/components/ui/tooltip'
import { useCollectionFilter } from '@/contexts/collection-filter-context'
import { useDateLocale, useDisplayLocale } from '@/hooks/use-display-locale'
import { useFeatureFlags } from '@/hooks/use-feature-flags'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { assets } from '@/lib/api'
import { assetTypeKey } from '@/lib/asset-types'
import { localDateString } from '@/lib/date-utils'
import { formatCurrency, formatUnits, ltrAmount } from '@/lib/format'
import { fetchMarket } from '@/lib/market-watch'
import type { StockChartView } from '@/lib/stock-charts'
import {
  adjustedAveragePrice, asToday, changeSincePurchase, currentStockFilter, displayTicker, fetchStockMarket, filterStocks, formatPercent,
  isClosedToday, nextStockSort, NO_STOCK_FILTER, oldestQuote, profitInPrimary, resultTotals, sortStocks, stockTotals, toneOf, toNumber, upsideToCost,
  withPayoutsInPrimary, withPayoutsPct,
  type ResultPeriod, type ResultTotals, type StockFilter, type StockPosition, type StockSort, type StockSortKey,
} from '@/lib/stock-market'
import { cn } from '@/lib/utils'

// The chart library only loads with the tab that draws with it.
const StockCharts = lazy(() => import('@/components/stock-charts'))
const SymbolChart = lazy(() => import('@/components/symbol-chart'))

// The server keeps each quote for 15 minutes, so most of these reads never
// reach Yahoo; asking more often only shows a new quote sooner.
const REFRESH_MS = 5 * 60 * 1000

const TX_LABEL = { buy: 'assets.txBuy', sell: 'assets.txSell', split: 'assets.txSplit' } as const

function StockLogo({ url }: { url: string | null }) {
  const [failed, setFailed] = useState(false)
  const showImage = !!url && !failed
  return (
    <span className={cn(
      'flex h-8 w-8 shrink-0 items-center justify-center overflow-hidden rounded-lg',
      showImage ? 'border border-border bg-white' : 'bg-muted text-muted-foreground',
    )}>
      {showImage
        ? <img src={url} alt="" className="h-full w-full object-contain" onError={() => setFailed(true)} />
        : <ChartCandlestick size={16} aria-hidden="true" />}
    </span>
  )
}

const RESULT_PERIODS: ResultPeriod[] = ['day', 'week', 'month', 'year']

export default function StockMarketPage() {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const dateLocale = useDateLocale()
  const { mask } = usePrivacyMode()
  const { activeWalletIds } = useCollectionFilter()
  const [sort, setSort] = useState<StockSort>({ key: 'dayChange', direction: 'desc' })
  const [chosenFilter, setFilter] = useState<StockFilter>(NO_STOCK_FILTER)
  const [chartView, setChartView] = useState<StockChartView>({ group: 'type', unit: 'amount', measure: 'profit' })
  const [expandedId, setExpandedId] = useState<string | null>(null)

  const { data, isPending, isError, refetch } = useQuery({
    queryKey: ['stock-market'],
    queryFn: fetchStockMarket,
    staleTime: 0,
    refetchInterval: REFRESH_MS,
  })
  // Indices are behind the server's market indices switch (ADR F0021).
  // Asked only once the server's flags are read, so a server with the
  // switch off is never asked.
  const flags = useFeatureFlags()
  const benchmarksEnabled = flags.isKnown && flags.benchmarksEnabled
  const { data: market, isError: marketFailed } = useQuery({
    queryKey: ['stock-market', 'market'],
    queryFn: fetchMarket,
    enabled: benchmarksEnabled,
    staleTime: 0,
    refetchInterval: REFRESH_MS,
  })
  const marketItems = useMemo(() => (benchmarksEnabled ? market?.items ?? [] : []), [benchmarksEnabled, market])

  // The active collection narrows the page to its wallets, as on the assets page.
  const positions = useMemo(() => {
    const all = data?.positions ?? []
    if (!activeWalletIds) return all
    return all.filter((p) => p.group_id && activeWalletIds.includes(p.group_id))
  }, [data, activeWalletIds])
  const typeName = useCallback((type: string) => t(assetTypeKey(type)), [t])
  const filter = useMemo(() => currentStockFilter(positions, chosenFilter), [positions, chosenFilter])
  const shown = useMemo(() => filterStocks(positions, filter), [positions, filter])
  // The totals are of what the filters leave on screen.
  const totals = useMemo(() => stockTotals(shown), [shown])
  const results = useMemo(() => RESULT_PERIODS.map((period) => ({ period, totals: resultTotals(shown, period) })), [shown])
  const resultCards = results.filter(({ totals }) => !totals.empty)
  // With no cost known in the whole selection, "0" would read as free.
  const hasCost = totals.profitPct != null

  const primary = data?.primary_currency ?? 'USD'
  // In a workspace kept in dollars the second line would repeat the first.
  const showUsd = primary !== 'USD'
  const quotedAt = oldestQuote(positions)
  // The active collection can leave an exchange out.
  const exchanges = (data?.exchanges ?? []).filter((day) => positions.some((p) => p.exchange === day.exchange))

  // The Today column is of today alone, while the day's card keeps the last
  // session with its date (ADR F0073). The holdings it leaves at 0% stay in
  // the order of that session.
  const today = localDateString()
  const todays = sortStocks(shown, sort, locale).map((position) => asToday(position, exchanges, today))
  const rows = sortStocks(todays, sort, locale)
  const day = resultTotals(todays, 'day')

  const columns: { key: StockSortKey; label: string; text?: boolean; hint?: string }[] = [
    { key: 'asset', label: t('assets.colAsset'), text: true },
    { key: 'units', label: t('assets.colQuantity') },
    { key: 'price', label: t('stockMarket.colPrice'), hint: t('stockMarket.adjustedPriceHint') },
    { key: 'dayChange', label: t('stockMarket.colDayChange'), hint: t('stockMarket.colDayChangeHint') },
    { key: 'invested', label: t('assets.colInvested') },
    { key: 'value', label: t('stockMarket.colValue') },
    { key: 'profit', label: t('stockMarket.colProfit') },
    { key: 'profitPct', label: t('stockMarket.colProfitPct') },
    { key: 'withPayouts', label: t('stockMarket.withPayouts'), hint: t('stockMarket.withPayoutsHint') },
    { key: 'upside', label: t('stockMarket.colUpside'), hint: t('stockMarket.upsideHint') },
  ]

  const money = (value: string | number | null, currency: string) =>
    value == null ? '—' : mask(formatCurrency(Number(value), currency, locale))

  return (
    <div>
      <PageHeader section={t('nav.groupAnalysis')} title={t('stockMarket.title')} />

      {isPending ? (
        // Quotes the instance has not read in 15 minutes are asked of Yahoo first.
        <LoadingNotice message={t('stockMarket.loadingQuotes')}>
          {Array.from({ length: 6 }, (_, i) => <Skeleton key={i} className="h-12 w-full rounded-lg" />)}
        </LoadingNotice>
      ) : isError && !data ? (
        <div role="alert" className="flex flex-col items-center gap-3 rounded-xl border border-border bg-card p-8 text-center text-sm">
          <span>{t('stockMarket.loadError')}</span>
          <Button variant="outline" size="sm" onClick={() => void refetch()}>{t('common.retry')}</Button>
        </div>
      ) : positions.length === 0 ? (
        <div className="flex flex-col items-center gap-3 rounded-xl border border-border bg-card p-8 text-center text-sm">
          <span className="text-muted-foreground">{t('stockMarket.empty')}</span>
          <Button asChild variant="outline" size="sm"><Link to="/assets">{t('stockMarket.openAssets')}</Link></Button>
        </div>
      ) : (
        <>
          <MarketClosedNotice exchanges={exchanges} />
          <p className="mb-3 text-xs text-muted-foreground">
            {quotedAt && (
              <>
                {t('stockMarket.quotedAt', {
                  time: new Date(quotedAt).toLocaleTimeString(dateLocale, { hour: '2-digit', minute: '2-digit' }),
                })}{' '}
              </>
            )}
            {t('stockMarket.delayNote')}
          </p>
          {resultCards.length > 0 && (
            <div className="@container mb-3">
              <div className="grid gap-2 @xl:grid-cols-2 @6xl:grid-cols-4">
                {resultCards.map(({ period, totals }) => (
                  <ResultCard key={period} period={period} totals={totals} primary={primary} locale={locale} dateLocale={dateLocale} money={money} />
                ))}
              </div>
            </div>
          )}
          <StockFilterBar
            positions={positions}
            shownCount={shown.length}
            filter={filter}
            onChange={setFilter}
            typeName={typeName}
          />
          <Tabs defaultValue="table" className="gap-3">
            <TabsList variant="line" aria-label={t('stockMarket.views')}>
              <TabsTrigger value="table" className="flex-none cursor-pointer px-3 after:bg-primary">{t('stockMarket.tableTab')}</TabsTrigger>
              <TabsTrigger value="charts" className="flex-none cursor-pointer px-3 after:bg-primary">{t('stockMarket.chartsTab')}</TabsTrigger>
              {benchmarksEnabled && (
                <TabsTrigger value="market" className="flex-none cursor-pointer px-3 after:bg-primary">{t('stockMarket.marketTab')}</TabsTrigger>
              )}
            </TabsList>
            <TabsContent value="table" className="min-w-0">
              <div className="@container overflow-hidden rounded-xl border border-border bg-card shadow-sm">
                <Table aria-label={t('stockMarket.title')}>
                  <TableHeader>
                    <TableRow className="hover:bg-transparent">
                      {columns.map(({ key, label, text, hint }) => {
                        const active = sort?.key === key
                        const button = (
                          <button
                            type="button"
                            onClick={() => setSort(nextStockSort(sort, key))}
                            className="inline-flex cursor-pointer items-center gap-1 rounded-sm transition-colors hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                          >
                            {label}
                            {active && (sort.direction === 'asc'
                              ? <ArrowUp size={12} aria-hidden="true" />
                              : <ArrowDown size={12} aria-hidden="true" />)}
                          </button>
                        )
                        return (
                          <TableHead
                            key={key}
                            aria-sort={active ? (sort.direction === 'asc' ? 'ascending' : 'descending') : 'none'}
                            className={cn('text-xs text-muted-foreground', text ? 'first:ps-4' : 'text-end', 'last:pe-4')}
                          >
                            {hint ? <Hint label={hint}>{button}</Hint> : button}
                          </TableHead>
                        )
                      })}
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {rows.length === 0 && (
                      <TableRow className="hover:bg-transparent">
                        <TableCell colSpan={columns.length} className="p-0">
                          <p className="sticky start-0 w-[100cqw] max-w-full p-8 text-center text-muted-foreground">{t('stockMarket.noMatch')}</p>
                        </TableCell>
                      </TableRow>
                    )}
                    {rows.map((position) => (
                      <StockRow
                        key={position.asset_id}
                        position={position}
                        closed={isClosedToday(position, exchanges, today)}
                        primary={primary}
                        columnCount={columns.length}
                        expanded={expandedId === position.asset_id}
                        onToggle={() => setExpandedId(expandedId === position.asset_id ? null : position.asset_id)}
                        locale={locale}
                        dateLocale={dateLocale}
                        money={money}
                        mask={mask}
                      />
                    ))}
                  </TableBody>
                  <TableFooter>
                    <TableRow className="hover:bg-transparent tabular-nums">
                      <TableCell colSpan={3} className="ps-4">{t('stockMarket.total')}</TableCell>
                      <TableCell className="text-end">
                        <ChangeBadge value={day.empty ? null : day.pct}>{formatPercent(day.pct, locale)}</ChangeBadge>
                        {!day.empty && <span className="block text-[11px] font-normal text-muted-foreground">{money(day.amount, primary)}</span>}
                      </TableCell>
                      <TableCell className="text-end">
                        <Amounts
                          first={money(hasCost ? totals.invested : null, primary)}
                          second={showUsd && hasCost && money(totals.investedUsd, 'USD')}
                        />
                      </TableCell>
                      <TableCell className="text-end">
                        <Amounts first={money(totals.value, primary)} second={showUsd && money(totals.valueUsd, 'USD')} />
                      </TableCell>
                      <TableCell className={cn('text-end', toneOf(totals.profit))}>
                        <Amounts
                          first={money(hasCost ? totals.profit : null, primary)}
                          second={showUsd && hasCost && money(totals.profitUsd, 'USD')}
                        />
                      </TableCell>
                      <TableCell className={cn('text-end', toneOf(totals.profitPct))}>{formatPercent(totals.profitPct, locale)}</TableCell>
                      <TableCell className={cn('text-end', toneOf(totals.payouts ? totals.withPayoutsPct : null))}>
                        <Amounts
                          first={money(hasCost && totals.payouts ? totals.withPayouts : null, primary)}
                          second={showUsd && hasCost && !!totals.payouts && money(totals.withPayoutsUsd, 'USD')}
                          percent={hasCost && !!totals.payouts && formatPercent(totals.withPayoutsPct, locale)}
                          payouts={!!totals.payouts && money(totals.payouts, primary)}
                        />
                      </TableCell>
                      <TableCell className="pe-4 text-end">{formatPercent(totals.upside, locale)}</TableCell>
                    </TableRow>
                  </TableFooter>
                </Table>
              </div>
              {totals.partial && (
                <p className="mt-2 text-xs text-muted-foreground">{t('stockMarket.partialTotal')}</p>
              )}
            </TabsContent>
            <TabsContent value="charts" className="min-w-0">
              {shown.length === 0 ? (
                <p className="rounded-xl border border-border bg-card p-8 text-center text-sm text-muted-foreground">{t('stockMarket.noMatch')}</p>
              ) : (
                <Suspense fallback={<Skeleton className="h-96 w-full rounded-xl" />}>
                  <StockCharts
                    positions={positions}
                    shown={shown}
                    primary={primary}
                    view={chartView}
                    onViewChange={setChartView}
                    typeName={typeName}
                    showDay
                    market={marketItems}
                  />
                </Suspense>
              )}
            </TabsContent>
            {benchmarksEnabled && (
              <TabsContent value="market" className="min-w-0 space-y-4">
                {market
                  ? <MarketWatch items={marketItems} />
                  : marketFailed
                    ? <p role="alert" className="rounded-xl border border-border bg-card p-4 text-sm">{t('stockMarket.loadError')}</p>
                    : (
                      <LoadingNotice message={t('stockMarket.loadingQuotes')}>
                        <Skeleton className="h-64 w-full rounded-xl" />
                      </LoadingNotice>
                    )}
                {/* Brazilian bonds, for who keeps their money in reais (ADR F0028). */}
                {flags.tesouroEnabled && primary === 'BRL' && <TreasuryTable />}
              </TabsContent>
            )}
          </Tabs>
        </>
      )}
    </div>
  )
}

/** A period's result of the holdings on screen. Before the market opens the
 * day's quotes are the last trading day's, and the card says which day it is. */
function ResultCard({ period, totals, primary, locale, dateLocale, money }: {
  period: ResultPeriod
  totals: ResultTotals
  primary: string
  locale: string
  dateLocale: string
  money: (value: string | number | null, currency: string) => string
}) {
  const { t } = useTranslation()
  const isDay = period === 'day'
  const earlier = isDay && totals.date != null && totals.date < localDateString()
  const title = earlier
    ? t('stockMarket.dayResultOn', {
      date: new Date(`${totals.date}T12:00:00`).toLocaleDateString(dateLocale, { weekday: 'short', day: '2-digit', month: '2-digit' }),
    })
    : t(`stockMarket.${period}Result`)
  return (
    <section aria-label={title} className="min-w-0 rounded-xl border border-border bg-card px-3 py-2 shadow-sm">
      <div className="flex items-baseline justify-between gap-x-3">
        <Hint label={t(isDay ? 'stockMarket.dayResultHint' : 'stockMarket.periodResultHint')}>
          <span tabIndex={0} className="cursor-default rounded-sm text-xs text-muted-foreground underline decoration-dotted underline-offset-4 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
            {title}
          </span>
        </Hint>
        {totals.outsideSession > 0 && (
          <span className="text-end text-[11px] text-muted-foreground">{t('stockMarket.outsideSession', { n: totals.outsideSession })}</span>
        )}
        {!isDay && totals.missing > 0 && (
          <span className="text-end text-[11px] text-muted-foreground">{t('stockMarket.missingStartPrice', { n: totals.missing })}</span>
        )}
      </div>
      <div className="mt-1 flex flex-wrap items-center gap-x-2 whitespace-nowrap tabular-nums">
        <span className={cn('text-base font-semibold', toneOf(totals.amount))}>{money(totals.amount, primary)}</span>
        <span className="text-xs"><ChangeBadge value={totals.pct}>{formatPercent(totals.pct, locale)}</ChangeBadge></span>
        <span className="text-xs text-muted-foreground @max-xl:ms-auto">
          <span className={toneOf(1)}>▲ {totals.up}</span>
          <span className="mx-1" aria-hidden="true">·</span>
          <span className={toneOf(-1)}>▼ {totals.down}</span>
          <span className="sr-only">{t('stockMarket.dayUpDown', { up: totals.up, down: totals.down })}</span>
        </span>
      </div>
      {!!totals.payouts && (
        <Hint label={t('stockMarket.periodPayoutsHint', { paid: money(totals.payouts, primary), result: money(totals.withPayouts, primary) })}>
          <div tabIndex={0} className="mt-1 flex w-fit max-w-full cursor-default flex-wrap items-center gap-x-1 whitespace-nowrap rounded-sm text-[11px] tabular-nums text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
            <span className={cn('inline-flex items-center gap-1', toneOf(totals.payouts))}>
              <HandCoins size={13} aria-hidden="true" />
              <span className="sr-only">{t('nav.payouts')}</span>
              {money(totals.payouts, primary)}
            </span>
            <ArrowRight size={11} aria-hidden="true" />
            <span className={cn('font-medium', toneOf(totals.withPayouts))}>{money(totals.withPayouts, primary)}</span>
            <span className={toneOf(totals.withPayouts)}>{formatPercent(totals.withPayoutsPct, locale)}</span>
          </div>
        </Hint>
      )}
    </section>
  )
}

/** An amount with the same one in the other currency in grey under it, then
 * what a profit adds: its percentage of the cost, and what was paid in it. */
function Amounts({ first, second, percent, payouts }: {
  first: string
  second: string | false | null
  percent?: string | false
  payouts?: string | false
}) {
  const { t } = useTranslation()
  const line = 'block text-[11px] font-normal'
  return (
    <>
      {first}
      {second && <span className={cn(line, 'text-muted-foreground')}>{second}</span>}
      {percent && <span className={line}>{percent}</span>}
      {/* What was paid is a gain even under a loss. */}
      {payouts && <span className={cn(line, toneOf(1))}>{t('stockMarket.payoutsLine', { amount: payouts })}</span>}
    </>
  )
}

// About what fits in the badge's widest size.
const LONG_WALLET_NAME = 18

/** Which wallet holds the units, under them. A long name is cut, so it does
 * not widen the column, and its hint has it in full. */
function WalletBadge({ name }: { name: string }) {
  const { t } = useTranslation()
  const long = name.length > LONG_WALLET_NAME
  const badge = (
    <Badge variant="outline" tabIndex={long ? 0 : undefined} className="ms-auto mt-0.5 flex max-w-28 px-1.5 py-0 text-[10px] text-muted-foreground">
      <span className="sr-only">{t('assets.wallet')}:</span>
      <span className="min-w-0 truncate whitespace-nowrap">{name}</span>
    </Badge>
  )
  return long ? <Hint label={name}>{badge}</Hint> : badge
}

function StockRow({
  position, closed, primary, columnCount, expanded, onToggle, locale, dateLocale, money, mask,
}: {
  position: StockPosition
  /** Its exchange has no trading today. */
  closed: boolean
  primary: string
  columnCount: number
  expanded: boolean
  onToggle: () => void
  locale: string
  dateLocale: string
  money: (value: string | number | null, currency: string) => string
  mask: (value: string) => string
}) {
  const { t } = useTranslation()
  const detailId = useId()
  const ticker = displayTicker(position.ticker)
  const dayChange = toNumber(position.day_change_pct)
  const profit = toNumber(position.profit)
  const Chevron = expanded ? ChevronDown : ChevronRight
  const foreign = position.currency !== primary
  // Without an exchange rate there is only the holding's own currency to show.
  // Each holding reads in its own currency, as on the assets page; one in
  // another currency than the primary is converted under it.
  const converted = !foreign || position.value == null || position.value_primary != null
  const amounts = (own: string | number | null, inPrimary: string | number | null) => ({
    first: money(own, position.currency),
    second: foreign && converted && own != null && inPrimary != null && money(inPrimary, primary),
  })
  const payouts = toNumber(position.payouts)
  // With nothing paid it would repeat the profit beside it.
  const withPayouts = profit == null || !payouts ? null : profit + payouts
  const earnedPct = withPayouts == null ? null : withPayoutsPct(position)
  const profitPct = toNumber(position.profit_pct)
  const adjustedPrice = adjustedAveragePrice(position)
  const worth = amounts(position.value, position.value_primary)

  return (
    <Fragment>
      <TableRow className="cursor-pointer tabular-nums" onClick={onToggle}>
        <TableCell className="ps-4">
          <div className="flex items-center gap-2.5">
            <button
              type="button"
              aria-expanded={expanded}
              aria-controls={expanded ? detailId : undefined}
              aria-label={t('stockMarket.showTransactions', { ticker })}
              // The row toggles too; without this one click would do it twice.
              onClick={(event) => { event.stopPropagation(); onToggle() }}
              className="cursor-pointer rounded-md p-0.5 text-muted-foreground transition-colors hover:bg-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              <Chevron size={15} aria-hidden="true" className="rtl:data-[closed=true]:rotate-180" data-closed={!expanded} />
            </button>
            <StockLogo url={position.logo_url} />
            <div className="min-w-0">
              <span className="flex items-center gap-1.5">
                <span className="font-semibold">{ticker}</span>
                <Badge variant="secondary" className="px-1.5 py-0 text-[10px]">{t(assetTypeKey(position.type))}</Badge>
              </span>
              <span className="block max-w-28 truncate text-[11px] text-muted-foreground">{position.name}</span>
            </div>
          </div>
        </TableCell>
        <TableCell className="text-end">
          {mask(formatUnits(Number(position.units), locale))}
          {position.wallet_name && <WalletBadge name={position.wallet_name} />}
        </TableCell>
        <TableCell className="text-end">
          {money(position.price, position.currency)}
          {position.unconfirmed_withdrawal && (
            <Hint label={t('assets.unconfirmedWithdrawal.badgeHint')}>
              <Badge variant="outline" tabIndex={0} className="ms-1.5 px-1 py-0 text-[10px]">{t('assets.unconfirmedWithdrawal.badge')}</Badge>
            </Hint>
          )}
          {position.is_saved_price && !position.unconfirmed_withdrawal && (
            <Hint label={t('stockMarket.savedPriceHint', {
              date: position.quoted_at ? new Date(position.quoted_at).toLocaleString(dateLocale, { dateStyle: 'short', timeStyle: 'short' }) : '—',
            })}>
              <Badge variant="outline" tabIndex={0} className="ms-1.5 px-1 py-0 text-[10px]">{t('stockMarket.savedPrice')}</Badge>
            </Hint>
          )}
          <span className="block text-[11px] text-muted-foreground">
            {t('stockMarket.averageLine', { price: money(position.average_price, position.currency) })}
          </span>
          {adjustedPrice != null && (
            <span className="block text-[11px] text-muted-foreground">
              {t('stockMarket.adjustedLine', { price: money(adjustedPrice, position.currency) })}
            </span>
          )}
        </TableCell>
        <TableCell className="text-end">
          {closed ? (
            <span className="text-muted-foreground">
              {formatPercent(0, locale)}
              <span className="block text-[11px]">{t('stockMarket.closedToday')}</span>
            </span>
          ) : (
            <>
              <ChangeBadge value={dayChange}>{formatPercent(dayChange, locale)}</ChangeBadge>
              {position.day_change != null && (
                <span className="block text-[11px] font-normal text-muted-foreground">{money(position.day_change, position.currency)}</span>
              )}
            </>
          )}
        </TableCell>
        <TableCell className="text-end">
          <Amounts {...amounts(position.invested, position.invested_primary)} />
        </TableCell>
        <TableCell className="text-end font-semibold">
          <Amounts {...worth} second={converted ? worth.second : t('assets.noFxRate')} />
        </TableCell>
        <TableCell className={cn('text-end', toneOf(profit))}>
          <Amounts {...amounts(position.profit, profitInPrimary(position))} />
        </TableCell>
        <TableCell className={cn('text-end font-medium', toneOf(profitPct))}>{formatPercent(profitPct, locale)}</TableCell>
        <TableCell className={cn('text-end', toneOf(withPayouts))}>
          <Amounts
            {...amounts(withPayouts, withPayoutsInPrimary(position))}
            percent={earnedPct != null && formatPercent(earnedPct, locale)}
            payouts={!!payouts && money(payouts, position.currency)}
          />
        </TableCell>
        <TableCell className="pe-4 text-end">
          {formatPercent(upsideToCost(toNumber(position.invested), toNumber(position.value)), locale)}
        </TableCell>
      </TableRow>
      {expanded && (
        <TableRow id={detailId} className="hover:bg-transparent">
          <TableCell colSpan={columnCount} className="bg-muted/20 p-0">
            {/* Pinned to the visible part of the card while the table scrolls sideways. */}
            <div className="sticky start-0 w-[100cqw] max-w-full space-y-4 p-4">
              <Suspense fallback={<Skeleton className="h-52 w-full rounded-lg" />}>
                <SymbolChart symbol={position.ticker} name={position.ticker} format={(value) => money(value, position.currency)} />
              </Suspense>
              <StockLedger position={position} locale={locale} dateLocale={dateLocale} money={money} mask={mask} />
            </div>
          </TableCell>
        </TableRow>
      )}
    </Fragment>
  )
}

/** The holding's purchases, sales and splits by date. Read-only: they are edited on the assets page. */
function StockLedger({ position, locale, dateLocale, money, mask }: {
  position: StockPosition
  locale: string
  dateLocale: string
  money: (value: string | number | null, currency: string) => string
  mask: (value: string) => string
}) {
  const { t } = useTranslation()
  const { data: ledger, isPending, isError } = useQuery({
    queryKey: ['asset-transactions', position.asset_id],
    queryFn: () => assets.transactions(position.asset_id),
  })
  const price = toNumber(position.price)

  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between gap-3">
        <p className="text-xs font-semibold text-muted-foreground">{t('assets.ledgerTitle')}</p>
        <Button asChild variant="outline" size="sm"><Link to="/assets">{t('stockMarket.openAssets')}</Link></Button>
      </div>
      {isPending ? (
        <Skeleton className="h-16 w-full rounded-lg" />
      ) : isError ? (
        <p role="alert" className="text-xs">{t('stockMarket.loadError')}</p>
      ) : ledger.length === 0 ? (
        <p className="text-xs text-muted-foreground">{t('assets.noLedgerYet')}</p>
      ) : (
        <div className="rounded-lg border border-border bg-card">
          <Table aria-label={t('assets.ledgerTitle')} className="text-xs tabular-nums">
            <TableHeader>
              <TableRow className="hover:bg-transparent">
                <TableHead className="ps-3">{t('stockMarket.colDate')}</TableHead>
                <TableHead>{t('assets.txType')}</TableHead>
                <TableHead className="text-end">{t('assets.colQuantity')}</TableHead>
                <TableHead className="text-end">{t('assets.unitPrice')}</TableHead>
                <TableHead className="text-end">{t('assets.txTotal')}</TableHead>
                <TableHead className="pe-3 text-end">{t('stockMarket.colSince')}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {ledger.map((tx) => {
                const since = changeSincePurchase(tx, ledger, price)
                const split = tx.kind === 'split'
                return (
                  <TableRow key={tx.id}>
                    <TableCell className="ps-3">{new Date(`${tx.date}T00:00:00`).toLocaleDateString(dateLocale)}</TableCell>
                    <TableCell>{t(TX_LABEL[tx.kind])}</TableCell>
                    <TableCell className="text-end">
                      {split ? ltrAmount(`${tx.old_units} → ${tx.new_units}`) : mask(formatUnits(tx.quantity, locale))}
                    </TableCell>
                    <TableCell className="text-end">{split ? '—' : money(tx.price, position.currency)}</TableCell>
                    <TableCell className="text-end">{split ? '—' : money(tx.quantity * tx.price, position.currency)}</TableCell>
                    <TableCell className={cn('pe-3 text-end font-medium', toneOf(since))}>{formatPercent(since, locale)}</TableCell>
                  </TableRow>
                )
              })}
            </TableBody>
          </Table>
        </div>
      )}
    </div>
  )
}
