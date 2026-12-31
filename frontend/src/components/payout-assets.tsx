// What each holding pays (ADR F0013): the payouts page's second tab.
import { Fragment, lazy, Suspense, useId, useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { ArrowDown, ArrowUp, ChevronDown, ChevronRight, Coins, Landmark, Layers, User } from 'lucide-react'

import { FilterBar } from '@/components/filter-bar'
import { Button } from '@/components/ui/button'
import { LoadingNotice } from '@/components/loading-notice'
import { Skeleton } from '@/components/ui/skeleton'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { Hint } from '@/components/ui/tooltip'
import { useDateLocale, useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { formatCurrency, ltrAmount } from '@/lib/format'
import { investmentClassName } from '@/lib/investments'
import { currentMonth, monthLabel, shiftMonth } from '@/lib/month-utils'
import {
  currentPayoutFilter, fetchPayoutAssets, filterPayouts, FIRST_ASSET_SORT, incomeBy, nextAssetSort, NO_PAYOUT_FILTER,
  monthOf, payoutAssetTotals, payoutName, payoutTotal, sortPayoutAssets, walletsOf,
  type Payout, type PayoutAssetSort, type PayoutAssetSortKey, type PayoutFilter,
} from '@/lib/payouts'
import { sliceColor, sliceSlots } from '@/lib/stock-charts'
import { toneOf } from '@/lib/stock-market'
import { cn } from '@/lib/utils'

// The chart library only loads once there is something to draw.
const PayoutIncomeCharts = lazy(() => import('@/components/payout-income-charts'))

const SMALL = 'block text-xs font-normal text-muted-foreground'

export function PayoutAssets({ payouts, collection, filter: chosen, onFilter }: {
  /** The history, which each row opens its own part of. */
  payouts: Payout[]
  collection: { id: string; account_ids: string[]; wallet_ids: string[] } | null
  filter: PayoutFilter
  onFilter: (change: Partial<PayoutFilter>) => void
}) {
  const { t, i18n } = useTranslation()
  const locale = useDisplayLocale()
  const dateLocale = useDateLocale()
  const language = i18n.resolvedLanguage ?? i18n.language
  const { mask } = usePrivacyMode()
  // The last whole month: this one waits for its statements.
  const lastMonth = shiftMonth(currentMonth(), -1)
  const detailId = useId()
  const [expanded, setExpanded] = useState<string | null>(null)
  const [sort, setSort] = useState<PayoutAssetSort>(FIRST_ASSET_SORT)
  const { data, isPending, isError, refetch } = useQuery({
    queryKey: ['payouts', 'assets', collection?.id ?? null, collection?.account_ids, collection?.wallet_ids],
    queryFn: () => fetchPayoutAssets(collection?.id ?? null),
  })

  const items = useMemo(() => data?.items ?? [], [data])
  // The kind is the history's own filter; here it would hide everything.
  const filter = useMemo(() => currentPayoutFilter(items, { ...chosen, kind: [] }), [items, chosen])
  const shown = useMemo(() => filterPayouts(items, filter), [items, filter])
  const rows = useMemo(() => sortPayoutAssets(shown, sort), [shown, sort])
  // An asset keeps its colour under any filter, in the chart and in the table.
  const slots = useMemo(() => {
    const byAsset = (some: typeof items) => incomeBy(some, (item) => item.code)
    return sliceSlots(byAsset(items), byAsset(shown))
  }, [items, shown])
  const payoutById = useMemo(() => new Map(payouts.map((payout) => [payout.id, payout])), [payouts])
  const totals = useMemo(() => payoutAssetTotals(shown), [shown])

  if (isPending) {
    return (
      // Dividends the instance has not read lately are asked of Yahoo, one symbol at a time.
      <LoadingNotice message={t('common.loadingOnline')}>
        {Array.from({ length: 6 }, (_, i) => <Skeleton key={i} className="h-12 w-full rounded-lg" />)}
      </LoadingNotice>
    )
  }
  if (!data) {
    return (
      <div role="alert" className="flex flex-col items-center gap-3 rounded-xl border border-border bg-card p-8 text-center text-sm">
        <span>{isError && t('payouts.loadError')}</span>
        <Button variant="outline" size="sm" onClick={() => void refetch()}>{t('common.retry')}</Button>
      </div>
    )
  }
  if (items.length === 0) {
    return <p className="rounded-xl border border-border bg-card p-8 text-center text-sm text-muted-foreground">{t('payouts.emptyAssets')}</p>
  }

  const { people, primary_currency: primary } = data
  const money = (value: string | number | null, currency: string) =>
    value == null ? '—' : mask(formatCurrency(Number(value), currency, locale))
  // A fund can pay R$ 0.095 a unit, which two decimals would round to 0.10.
  const unitMoney = (value: string, currency: string) => ltrAmount(new Intl.NumberFormat(locale, {
    style: 'currency', currency, minimumFractionDigits: 2, maximumFractionDigits: 4,
  }).format(Number(value)))
  const yieldOf = (value: number | string | null) => (value == null ? '—' : ltrAmount(new Intl.NumberFormat(locale, {
    style: 'percent', minimumFractionDigits: 2, maximumFractionDigits: 2,
  }).format(Number(value) / 100)))
  const day = (value: string) => new Date(`${value}T00:00:00`).toLocaleDateString(dateLocale)
  const personName = (id: string) => people.find((person) => person.user_id === id)?.name ?? '—'
  const optionsOf = (values: string[], nameOf: (value: string) => string) => [...new Set(values)]
    .map((value) => ({ value, name: nameOf(value) }))
    .sort((a, b) => a.name.localeCompare(b.name, language))

  const colorOf = (code: string) => sliceColor(slots, code)

  // What the rows add up, each payout once. Closed positions are the history's (ADR F0061).
  const matching = [...new Set(shown.flatMap((item) => item.payout_ids))].flatMap((id) => payoutById.get(id) ?? [])
  const received = payoutTotal(matching)
  const monthReceived = payoutTotal(matching.filter((payout) => monthOf(payout) === lastMonth))
  // The estimated income is already in the middle of the donut.
  const cards = [
    { label: `${t('payouts.received')} · ${monthLabel(lastMonth, language)}`, value: money(monthReceived, primary), tone: toneOf(monthReceived) },
    { label: t('payouts.yield12'), value: yieldOf(totals.yield12m) },
    { label: `${t('payouts.received')} · ${t('payouts.currentHoldings')}`, value: money(received, primary), tone: toneOf(received) },
  ]
  const columns: { key: PayoutAssetSortKey; label: string; hint?: string }[] = [
    { key: 'asset', label: t('assets.colAsset') },
    { key: 'lastDividend', label: t('payouts.lastDividend') },
    { key: 'perMonth', label: t('payouts.perMonth'), hint: t('payouts.perMonthHint') },
    { key: 'yieldOnCost', label: t('payouts.yieldOnCost'), hint: t('payouts.yieldOnCostHint') },
    { key: 'yieldNow', label: t('payouts.yieldNow'), hint: t('payouts.yieldNowHint') },
    { key: 'yield12', label: t('payouts.yield12'), hint: t('payouts.yield12Hint') },
    { key: 'received', label: t('payouts.received') },
  ]

  return (
    <div className="space-y-4">
      <FilterBar
        search={filter.search}
        onSearch={(search) => onFilter({ search })}
        searchPlaceholder={t('stockMarket.searchPlaceholder')}
        sections={[
          {
            key: 'person', label: t('payouts.person'), Icon: User, chosen: filter.person,
            options: optionsOf(items.map((item) => item.user_id), personName),
            onChange: (person: string[]) => onFilter({ person }),
          },
          {
            key: 'wallet', label: t('assets.wallet'), Icon: Landmark, chosen: filter.wallet,
            options: optionsOf(items.flatMap(walletsOf), (value) => value || t('assets.noWallet')),
            onChange: (wallet: string[]) => onFilter({ wallet }),
          },
          {
            key: 'class', label: t('investments.colClass'), Icon: Layers, chosen: filter.assetClass,
            options: optionsOf(items.map((item) => item.asset_class), (value) => investmentClassName(t, value)),
            onChange: (assetClass: string[]) => onFilter({ assetClass }),
          },
          {
            key: 'currency', label: t('assets.currency'), Icon: Coins, chosen: filter.currency,
            options: optionsOf(items.map((item) => item.currency), (value) => value),
            onChange: (currency: string[]) => onFilter({ currency }),
          },
        ]}
        count={t('stockMarket.filteredCount', { shown: shown.length, total: items.length })}
        onClear={() => onFilter(NO_PAYOUT_FILTER)}
      />

      {rows.length === 0 ? (
        <p className="rounded-xl border border-border bg-card p-8 text-center text-sm text-muted-foreground">{t('stockMarket.noMatch')}</p>
      ) : (
        <>
          <Suspense fallback={<Skeleton className="h-72 w-full rounded-xl" />}>
            <PayoutIncomeCharts
              items={shown}
              currency={primary}
              colorOf={colorOf}
              className={(assetClass) => investmentClassName(t, assetClass)}
              personName={personName}
            />
          </Suspense>

          <dl className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            {cards.map((card) => (
              <div key={card.label} className="rounded-xl border border-border bg-card px-4 py-3 shadow-sm">
                <dt className="text-xs font-medium text-muted-foreground">{card.label}</dt>
                <dd className={cn('mt-1 text-lg font-semibold tabular-nums', card.tone)}>{card.value}</dd>
              </div>
            ))}
          </dl>

          <div className="@container overflow-hidden rounded-xl border border-border bg-card shadow-sm">
            <Table aria-label={t('payouts.assetsTab')}>
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  {columns.map(({ key, label, hint }) => {
                    const active = sort.key === key
                    const Arrow = sort.direction === 'asc' ? ArrowUp : ArrowDown
                    const button = (
                      <button
                        type="button"
                        onClick={() => setSort(nextAssetSort(sort, key))}
                        className="inline-flex cursor-pointer items-center gap-1 rounded-sm transition-colors hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                      >
                        {label}
                        {active && <Arrow size={12} aria-hidden="true" />}
                      </button>
                    )
                    return (
                      <TableHead
                        key={key}
                        aria-sort={active ? (sort.direction === 'asc' ? 'ascending' : 'descending') : 'none'}
                        className={cn('text-xs text-muted-foreground', key === 'asset' ? 'ps-4' : 'text-end', 'last:pe-4')}
                      >
                        {hint ? <Hint label={hint}>{button}</Hint> : button}
                      </TableHead>
                    )
                  })}
                </TableRow>
              </TableHeader>
              <TableBody>
                {rows.map((item) => {
                  const foreign = item.currency !== primary
                  // Converted on top, and what it is in its own currency under it.
                  const amounts = (own: string | null, converted: string | null) => (
                    foreign && converted != null
                      ? <>{money(converted, primary)}{own != null && <span className={SMALL}>{money(own, item.currency)}</span>}</>
                      : money(own ?? converted, own != null ? item.currency : primary)
                  )
                  const details = [payoutName(item), people.length > 1 && personName(item.user_id)].filter(Boolean).join(' · ')
                  const paid = item.payout_ids.flatMap((id) => payoutById.get(id) ?? [])
                  const open = expanded === item.asset_id
                  const toggle = () => setExpanded(open ? null : item.asset_id)
                  const Chevron = open ? ChevronDown : ChevronRight
                  return (
                    <Fragment key={item.asset_id}>
                      <TableRow className={cn('tabular-nums', paid.length > 0 && 'cursor-pointer')} onClick={paid.length > 0 ? toggle : undefined}>
                        <th scope="row" className="max-w-44 p-2 ps-4 text-start align-middle whitespace-nowrap sm:max-w-56">
                          <span className="flex items-center gap-2 font-medium">
                            {paid.length > 0 ? (
                              <button
                                type="button"
                                aria-expanded={open}
                                aria-controls={open ? detailId : undefined}
                                aria-label={`${t('payouts.title')}: ${item.code}`}
                                // The row toggles too; without this one click would do it twice.
                                onClick={(event) => { event.stopPropagation(); toggle() }}
                                className="cursor-pointer rounded-md p-0.5 text-muted-foreground transition-colors hover:bg-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                              >
                                <Chevron size={15} aria-hidden="true" className={open ? undefined : 'rtl:rotate-180'} />
                              </button>
                            ) : <span aria-hidden="true" className="w-[19px] shrink-0" />}
                            <span aria-hidden="true" className="size-2.5 shrink-0 rounded-full" style={{ backgroundColor: colorOf(item.code) }} />
                            <span className="truncate">{item.code}</span>
                          </span>
                          {details && <span className={`${SMALL} truncate ps-[45px]`}>{details}</span>}
                        </th>
                        <TableCell className={cn('text-end', toneOf(Number(item.last_dividend)))}>
                          {item.last_dividend == null ? '—' : unitMoney(item.last_dividend, item.currency)}
                          {item.last_ex_date && (
                            <span className={SMALL}>
                              {t('payouts.exDate', { date: day(item.last_ex_date) })}
                            </span>
                          )}
                          {item.last_paid_on && (
                            <span className={SMALL}>{t('payouts.paidOn', { date: day(item.last_paid_on) })}</span>
                          )}
                        </TableCell>
                        <TableCell className={cn('text-end font-medium', toneOf(Number(item.monthly_income)))}>
                          {amounts(item.monthly_income, item.monthly_income_primary)}
                          {!item.is_monthly && Number(item.monthly_income) > 0 && <span className={SMALL}>{t('payouts.average12')}</span>}
                        </TableCell>
                        <TableCell className="text-end">{yieldOf(item.yield_on_cost_pct)}</TableCell>
                        <TableCell className="text-end">{yieldOf(item.yield_pct)}</TableCell>
                        <TableCell className="text-end">{yieldOf(item.yield_12m_pct)}</TableCell>
                        <TableCell className={cn('pe-4 text-end', toneOf(Number(item.received_primary ?? item.received)))}>
                          {amounts(item.received, item.received_primary)}
                          {item.before_tax && <span className={SMALL}>{t('payouts.beforeTax')}</span>}
                        </TableCell>
                      </TableRow>
                      {open && paid.length > 0 && (
                        <TableRow id={detailId} className="hover:bg-transparent">
                          <TableCell colSpan={columns.length} className="bg-muted/20 p-0">
                            {/* Pinned to the visible part of the card while the table scrolls sideways. */}
                            <div className="sticky start-0 w-[100cqw] max-w-full p-4">
                              <AssetPayouts code={item.code} payouts={paid} primary={primary} money={money} unitMoney={unitMoney} day={day} />
                            </div>
                          </TableCell>
                        </TableRow>
                      )}
                    </Fragment>
                  )
                })}
              </TableBody>
            </Table>
          </div>
          <div className="space-y-1 text-xs text-muted-foreground">
            <p>{t('payouts.estimateNote')}</p>
            {totals.partial && <p>{t('payouts.assetsPartial')}</p>}
          </div>
        </>
      )}
    </div>
  )
}

const FIRST_PAYOUTS = 12

/** What one asset paid, newest first. Read-only: the history tab edits and deletes. */
function AssetPayouts({ code, payouts, primary, money, unitMoney, day }: {
  code: string
  payouts: Payout[]
  primary: string
  money: (value: string | number | null, currency: string) => string
  unitMoney: (value: string, currency: string) => string
  day: (value: string) => string
}) {
  const { t } = useTranslation()
  const [whole, setWhole] = useState(false)
  return (
    <div className="rounded-lg border border-border bg-card">
      <Table aria-label={`${t('payouts.title')}: ${code}`} className="text-xs tabular-nums">
        <TableHeader>
          <TableRow className="hover:bg-transparent">
            <TableHead className="ps-3">{t('transactions.date')}</TableHead>
            <TableHead className="hidden sm:table-cell">{t('payouts.kind')}</TableHead>
            <TableHead className="text-end">{t('payouts.perUnit')}</TableHead>
            <TableHead className="pe-3 text-end">{t('payouts.received')}</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {(whole ? payouts : payouts.slice(0, FIRST_PAYOUTS)).map((payout) => (
            <TableRow key={payout.id}>
              <TableCell className="ps-3">{day(payout.date)}</TableCell>
              <TableCell className="hidden sm:table-cell">{t(`payouts.kinds.${payout.kind}`)}</TableCell>
              <TableCell className="text-end">{payout.unit_amount == null ? '—' : unitMoney(payout.unit_amount, payout.currency)}</TableCell>
              <TableCell className={cn('pe-3 text-end font-medium', toneOf(Number(payout.amount)))}>
                {money(payout.amount, payout.currency)}
                {payout.currency !== primary && payout.amount_primary != null && (
                  <span className={SMALL}>{money(payout.amount_primary, primary)}</span>
                )}
                {payout.before_tax && <span className={SMALL}>{t('payouts.beforeTax')}</span>}
                {Number(payout.tax) > 0 && (
                  <span className={SMALL}>{t('payouts.taxWithheld', { amount: money(payout.tax, payout.currency) })}</span>
                )}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
      {payouts.length > FIRST_PAYOUTS && (
        <div className="border-t border-border p-1 text-center">
          <Button variant="ghost" size="sm" aria-expanded={whole} onClick={() => setWhole(!whole)}>
            {whole ? t('common.showLess') : t('common.showMore', { count: payouts.length - FIRST_PAYOUTS })}
          </Button>
        </div>
      )}
    </div>
  )
}
