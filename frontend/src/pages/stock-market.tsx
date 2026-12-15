import { Fragment, useCallback, useId, useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { ArrowDown, ArrowUp, ChartCandlestick, ChevronDown, ChevronRight } from 'lucide-react'

import { EnteredPriceMark } from '@/components/entered-price-mark'
import { PageHeader } from '@/components/page-header'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Skeleton } from '@/components/ui/skeleton'
import {
  Table, TableBody, TableCell, TableFooter, TableHead, TableHeader, TableRow,
} from '@/components/ui/table'
import { Hint } from '@/components/ui/tooltip'
import { useCollectionFilter } from '@/contexts/collection-filter-context'
import { useDateLocale, useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { assets } from '@/lib/api'
import { assetTypeKey } from '@/lib/asset-types'
import { formatCurrency, formatUnits, ltrAmount } from '@/lib/format'
import {
  changeSincePurchase, currentStockFilter, displayTicker, fetchStockMarket, filterStocks,
  nextStockSort, NO_STOCK_FILTER, oldestQuote, sortStocks, stockFilterOptions, stockTotals, toNumber,
  type StockFilter, type StockPosition, type StockSort, type StockSortKey,
} from '@/lib/stock-market'
import { cn } from '@/lib/utils'

// The server keeps each quote for 15 minutes, so most of these reads never
// reach Yahoo; asking more often only shows a new quote sooner.
const REFRESH_MS = 5 * 60 * 1000

const TX_LABEL = { buy: 'assets.txBuy', sell: 'assets.txSell', split: 'assets.txSplit' } as const

function toneOf(value: number | null): string | undefined {
  if (!value) return undefined
  return value > 0 ? 'text-emerald-700 dark:text-emerald-400' : 'text-rose-700 dark:text-rose-400'
}

function formatPercent(value: number | null, locale: string): string {
  if (value == null) return '—'
  return ltrAmount(new Intl.NumberFormat(locale, {
    style: 'percent', minimumFractionDigits: 2, maximumFractionDigits: 2, signDisplay: 'exceptZero',
  }).format(value / 100))
}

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

export default function StockMarketPage() {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const dateLocale = useDateLocale()
  const { mask } = usePrivacyMode()
  const { activeWalletIds } = useCollectionFilter()
  const [sort, setSort] = useState<StockSort>(null)
  const [chosenFilter, setFilter] = useState<StockFilter>(NO_STOCK_FILTER)
  const [expandedId, setExpandedId] = useState<string | null>(null)

  const { data, isPending, isError, refetch } = useQuery({
    queryKey: ['stock-market'],
    queryFn: fetchStockMarket,
    staleTime: 0,
    refetchInterval: REFRESH_MS,
  })

  // The active collection narrows the page to its wallets, as on the assets page.
  const positions = useMemo(() => {
    const all = data?.positions ?? []
    if (!activeWalletIds) return all
    return all.filter((p) => p.group_id && activeWalletIds.includes(p.group_id))
  }, [data, activeWalletIds])
  const typeName = useCallback((type: string) => t(assetTypeKey(type)), [t])
  const filter = useMemo(() => currentStockFilter(positions, chosenFilter), [positions, chosenFilter])
  const shown = useMemo(() => filterStocks(positions, filter), [positions, filter])
  const rows = useMemo(() => sortStocks(shown, sort, locale, typeName), [shown, sort, locale, typeName])
  // The totals are of what the filters leave on screen.
  const totals = useMemo(() => stockTotals(shown), [shown])
  // With no cost known in the whole selection, "0" would read as free.
  const hasCost = totals.profitPct != null
  const filtering = Object.values(filter).some((value) => value != null)

  const primary = data?.primary_currency ?? 'USD'
  // In a workspace kept in dollars the column would repeat the value.
  const showUsd = primary !== 'USD'
  const quotedAt = oldestQuote(positions)

  const columns: { key: StockSortKey; label: string; text?: boolean }[] = [
    { key: 'asset', label: t('assets.colAsset'), text: true },
    { key: 'type', label: t('assets.type'), text: true },
    { key: 'wallet', label: t('stockMarket.colWallet'), text: true },
    { key: 'units', label: t('assets.colQuantity') },
    { key: 'averagePrice', label: t('assets.colAvgPrice') },
    { key: 'price', label: t('assets.colCurrentPrice') },
    { key: 'dayChange', label: t('stockMarket.colDayChange') },
    { key: 'invested', label: t('assets.colInvested') },
    { key: 'value', label: t('stockMarket.colValue') },
    ...(showUsd ? [{ key: 'usd' as const, label: t('stockMarket.colUsd') }] : []),
    { key: 'profit', label: t('stockMarket.colProfit') },
    { key: 'profitPct', label: t('stockMarket.colProfitPct') },
  ]

  const filters: { key: keyof StockFilter; label: string; all: string; nameOf: (value: string) => string }[] = [
    { key: 'type', label: t('assets.type'), all: t('stockMarket.allTypes'), nameOf: typeName },
    { key: 'wallet', label: t('stockMarket.colWallet'), all: t('stockMarket.allWallets'), nameOf: (value) => value },
    { key: 'currency', label: t('assets.currency'), all: t('stockMarket.allCurrencies'), nameOf: (value) => value },
  ]

  const money = (value: string | number | null, currency: string) =>
    value == null ? '—' : mask(formatCurrency(Number(value), currency, locale))

  return (
    <div>
      <PageHeader section={t('nav.groupAnalysis')} title={t('stockMarket.title')} />

      {isPending ? (
        <div className="space-y-2" role="status" aria-label={t('common.loading')}>
          {Array.from({ length: 6 }, (_, i) => <Skeleton key={i} className="h-12 w-full rounded-lg" />)}
        </div>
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
          <div className="mb-3 flex flex-wrap items-center gap-2" role="group" aria-label={t('stockMarket.filters')}>
            {filters.map(({ key, label, all, nameOf }) => {
              const options = stockFilterOptions(positions, key)
                .map((value) => ({ value, name: nameOf(value) }))
                .sort((a, b) => a.name.localeCompare(b.name, locale))
              // With one value there is nothing to choose.
              if (options.length < 2) return null
              return (
                <Select
                  key={key}
                  // Prefixed so a broker can be called anything, "all" included.
                  value={filter[key] == null ? 'all' : `=${filter[key]}`}
                  onValueChange={(value) => setFilter({ ...filter, [key]: value === 'all' ? null : value.slice(1) })}
                >
                  <SelectTrigger size="sm" aria-label={label} className="max-w-full sm:max-w-60"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value="all">{all}</SelectItem>
                    {options.map(({ value, name }) => <SelectItem key={value} value={`=${value}`}>{name}</SelectItem>)}
                  </SelectContent>
                </Select>
              )
            })}
            {filtering && (
              <>
                <Button variant="ghost" size="sm" onClick={() => setFilter(NO_STOCK_FILTER)}>{t('transactions.clearFilters')}</Button>
                <span className="text-xs text-muted-foreground" role="status">
                  {t('stockMarket.filteredCount', { shown: shown.length, total: positions.length })}
                </span>
              </>
            )}
          </div>
          <div className="@container overflow-hidden rounded-xl border border-border bg-card shadow-sm">
            <Table aria-label={t('stockMarket.title')}>
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  {columns.map(({ key, label, text }) => {
                    const active = sort?.key === key
                    return (
                      <TableHead
                        key={key}
                        aria-sort={active ? (sort.direction === 'asc' ? 'ascending' : 'descending') : 'none'}
                        className={cn('text-xs text-muted-foreground', text ? 'first:ps-4' : 'text-end', 'last:pe-4')}
                      >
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
                    primary={primary}
                    showUsd={showUsd}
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
                  <TableCell colSpan={7} className="ps-4">{t('stockMarket.total')}</TableCell>
                  <TableCell className="text-end">{money(hasCost ? totals.invested : null, primary)}</TableCell>
                  <TableCell className="text-end">{money(totals.value, primary)}</TableCell>
                  {showUsd && <TableCell className="text-end">{money(totals.valueUsd, 'USD')}</TableCell>}
                  <TableCell className={cn('text-end', toneOf(totals.profit))}>{money(hasCost ? totals.profit : null, primary)}</TableCell>
                  <TableCell className={cn('pe-4 text-end', toneOf(totals.profitPct))}>{formatPercent(totals.profitPct, locale)}</TableCell>
                </TableRow>
              </TableFooter>
            </Table>
          </div>
          {totals.partial && (
            <p className="mt-2 text-xs text-muted-foreground">{t('stockMarket.partialTotal')}</p>
          )}
        </>
      )}
    </div>
  )
}

function StockRow({
  position, primary, showUsd, columnCount, expanded, onToggle, locale, dateLocale, money, mask,
}: {
  position: StockPosition
  primary: string
  showUsd: boolean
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
              <span className="block font-semibold">{ticker}</span>
              <span className="block max-w-28 truncate text-[11px] text-muted-foreground">{position.name}</span>
            </div>
          </div>
        </TableCell>
        <TableCell>{t(assetTypeKey(position.type))}</TableCell>
        <TableCell>{position.wallet_name ?? '—'}</TableCell>
        <TableCell className="text-end">{mask(formatUnits(Number(position.units), locale))}</TableCell>
        <TableCell className="text-end">
          {money(position.average_price, position.currency)}
          {position.average_price_entered && <EnteredPriceMark />}
        </TableCell>
        <TableCell className="text-end">
          {money(position.price, position.currency)}
          {position.is_saved_price && (
            <Hint label={t('stockMarket.savedPriceHint', {
              date: position.quoted_at ? new Date(position.quoted_at).toLocaleString(dateLocale, { dateStyle: 'short', timeStyle: 'short' }) : '—',
            })}>
              <Badge variant="outline" tabIndex={0} className="ms-1.5 px-1 py-0 text-[10px]">{t('stockMarket.savedPrice')}</Badge>
            </Hint>
          )}
        </TableCell>
        <TableCell className={cn('text-end font-medium', toneOf(dayChange))}>{formatPercent(dayChange, locale)}</TableCell>
        <TableCell className="text-end">{money(position.invested, position.currency)}</TableCell>
        <TableCell className="text-end font-semibold">
          {money(position.value, position.currency)}
          {foreign && position.value != null && (
            <span className="block text-[11px] font-normal text-muted-foreground">
              {position.value_primary != null ? money(position.value_primary, primary) : t('assets.noFxRate')}
            </span>
          )}
        </TableCell>
        {showUsd && <TableCell className="text-end">{money(position.value_usd, 'USD')}</TableCell>}
        <TableCell className={cn('text-end', toneOf(profit))}>{money(position.profit, position.currency)}</TableCell>
        <TableCell className={cn('pe-4 text-end', toneOf(profit))}>{formatPercent(toNumber(position.profit_pct), locale)}</TableCell>
      </TableRow>
      {expanded && (
        <TableRow id={detailId} className="hover:bg-transparent">
          <TableCell colSpan={columnCount} className="bg-muted/20 p-0">
            {/* Pinned to the visible part of the card while the table scrolls sideways. */}
            <div className="sticky start-0 w-[100cqw] max-w-full p-4">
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
