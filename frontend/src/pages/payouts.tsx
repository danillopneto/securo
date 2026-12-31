// Payouts: what each asset pays (ADR F0013), and what was paid month by month (ADR F0012).
import { Fragment, lazy, Suspense, useMemo, useState, type ReactNode } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Coins, FileUp, HandCoins, Landmark, Layers, Pencil, Plus, Trash2, User, X } from 'lucide-react'
import { toast } from 'sonner'

import { FilterBar } from '@/components/filter-bar'
import { PageHeader } from '@/components/page-header'
import { PeriodBar } from '@/components/period-bar'
import { PayoutAssets } from '@/components/payout-assets'
import { PayoutDialog } from '@/components/payout-dialog'
import { PayoutImportDialog } from '@/components/payout-import-dialog'
import { PayoutLegend } from '@/components/payout-legend'
import { PayoutPlace } from '@/components/payout-place'
import { PayoutReview } from '@/components/payout-review'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Skeleton } from '@/components/ui/skeleton'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Hint } from '@/components/ui/tooltip'
import { useAuth } from '@/contexts/auth-context'
import { useCollectionFilter } from '@/contexts/collection-filter-context'
import { useWorkspace } from '@/contexts/workspace-context'
import { useDateLocale, useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { extractApiError } from '@/lib/api-errors'
import { localDateString } from '@/lib/date-utils'
import { formatCurrency } from '@/lib/format'
import { investmentClassName } from '@/lib/investments'
import { monthLabel } from '@/lib/month-utils'
import { sliceColor, sliceSlots } from '@/lib/stock-charts'
import { pickPeriod, wholeSpan, windowOf, type Period } from '@/lib/period-bar'
import type { PeriodWindow } from '@/lib/report-period'
import { invalidatePayoutQueries,
  currentPayoutFilter, deletePayout, fetchPayoutAssets, fetchPayouts, filterPayouts, firstPayoutDay, groupByMonth, incomeBy, NO_PAYOUT_FILTER,
  payoutBuckets, payoutName, payoutsBetween, payoutTotal, receivedByAsset, walletsOf,
  type Payout, type PayoutFilter,
} from '@/lib/payouts'

// The chart library only loads once there is something to draw.
const PayoutChart = lazy(() => import('@/components/payout-chart'))

const PAGE_SIZE = 100

function MonthHeading({ pressed, onClick, children }: {
  pressed: boolean
  onClick?: () => void
  children: ReactNode
}) {
  const look = 'flex w-full items-center justify-between gap-4 text-xs font-semibold'
  return onClick ? (
    <button
      type="button"
      aria-pressed={pressed}
      onClick={onClick}
      className={`${look} cursor-pointer rounded-sm hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring`}
    >
      {children}
    </button>
  ) : <div className={look}>{children}</div>
}

export default function PayoutsPage() {
  const { t, i18n } = useTranslation()
  const locale = useDisplayLocale()
  const dateLocale = useDateLocale()
  const language = i18n.resolvedLanguage ?? i18n.language
  const { mask } = usePrivacyMode()
  const { user } = useAuth()
  const { canWrite } = useWorkspace()
  const queryClient = useQueryClient()

  const { activeCollection } = useCollectionFilter()
  const collectionId = activeCollection?.id ?? null
  const { data, isPending, isError, refetch } = useQuery({
    // The members too, so editing the collection reads the list again.
    queryKey: ['payouts', 'list', collectionId, activeCollection?.account_ids, activeCollection?.wallet_ids],
    queryFn: () => fetchPayouts(collectionId),
  })
  const [chosenFilter, setFilterState] = useState<PayoutFilter>(NO_PAYOUT_FILTER)
  const today = localDateString()
  const [period, setPeriodState] = useState<Period>(() => pickPeriod('this_month', today))
  // The bar picked on the chart, by its first day. It narrows the list and not the chart.
  const [picked, setPicked] = useState<string | null>(null)
  const [limit, setLimit] = useState(PAGE_SIZE)
  const [editing, setEditing] = useState<Payout | 'new' | null>(null)
  const [importing, setImporting] = useState(false)
  const [deleting, setDeleting] = useState<Payout | null>(null)

  const setFilter = (change: Partial<PayoutFilter>) => {
    setFilterState((current) => ({ ...current, ...change }))
    setLimit(PAGE_SIZE)
  }
  const setPeriod = (next: Period) => {
    setPeriodState(next)
    setPicked(null)
    setLimit(PAGE_SIZE)
  }
  const pickBar = (from: string) => {
    setPicked((current) => (current === from ? null : from))
    setLimit(PAGE_SIZE)
  }

  const items = useMemo(() => data?.items ?? [], [data])
  const people = data?.people ?? []
  const primary = data?.primary_currency ?? 'USD'
  const first = firstPayoutDay(items) ?? today
  const { interval } = period
  const filter = useMemo(() => currentPayoutFilter(items, chosenFilter), [items, chosenFilter])
  const matching = useMemo(() => filterPayouts(items, filter), [items, filter])
  const range = useMemo(() => windowOf(period, today, first), [period, today, first])
  const buckets = useMemo(() => payoutBuckets(matching, range, interval), [matching, range, interval])
  const inPeriod = useMemo(() => payoutsBetween(matching, range), [matching, range])
  // The By asset tab's own request, already made: an asset has one colour on both tabs.
  const { data: held } = useQuery({
    queryKey: ['payouts', 'assets', collectionId, activeCollection?.account_ids, activeCollection?.wallet_ids],
    queryFn: () => fetchPayoutAssets(collectionId),
  })
  const slots = useMemo(() => {
    const first = incomeBy(held?.items ?? [], (item) => item.code)
    const known = new Set(first.map(({ key }) => key))
    // Then what is no longer held, or pays by no known month, by what it paid.
    return sliceSlots([...first, ...receivedByAsset(items).filter(({ key }) => !known.has(key))], receivedByAsset(inPeriod))
  }, [held, items, inPeriod])
  const colorOf = (code: string) => sliceColor(slots, code)
  const pickedBar = buckets.find((bucket) => bucket.from === picked)
  const listed = pickedBar ? payoutsBetween(inPeriod, pickedBar) : inPeriod
  const monthTotals = new Map(groupByMonth(listed).map((group) => [group.month, payoutTotal(group.items)]))
  const beforeTax = inPeriod.some((item) => item.before_tax)
  const unconverted = inPeriod.some((item) => item.amount_primary == null)

  const removal = useMutation({
    mutationFn: (payout: Payout) => deletePayout(payout.id),
    onSuccess: () => {
      setDeleting(null)
      invalidatePayoutQueries(queryClient)
      toast.success(t('payouts.deleted'))
    },
    onError: (error) => toast.error(extractApiError(error, t('common.error'))),
  })

  const money = (value: number | string, currency: string) => mask(formatCurrency(Number(value), currency, locale))
  const day = (value: string) => new Date(`${value}T00:00:00`).toLocaleDateString(dateLocale)
  const personName = (id: string) => people.find((person) => person.user_id === id)?.name ?? '—'
  const named = (key: string) => {
    const text = monthLabel(key, language)
    return text.charAt(0).toLocaleUpperCase(language) + text.slice(1)
  }
  const windowName = (window: PeriodWindow) => {
    if (window.from === window.to) return day(window.from)
    const span = wholeSpan(window, today)
    if (span === 'month') return named(window.from.slice(0, 7))
    return span === 'year' ? window.from.slice(0, 4) : `${day(window.from)} – ${day(window.to)}`
  }
  const tickOf = (from: string) => {
    if (interval === 'yearly') return from.slice(0, 4)
    return new Date(`${from}T00:00:00`).toLocaleDateString(language, interval === 'monthly'
      ? { month: 'short', year: '2-digit' }
      : { day: '2-digit', month: '2-digit' })
  }

  const optionsOf = (values: string[], nameOf: (value: string) => string) => [...new Set(values)]
    .map((value) => ({ value, name: nameOf(value) }))
    .sort((a, b) => a.name.localeCompare(b.name, language))
  const sections = [
    {
      key: 'person', label: t('payouts.person'), Icon: User, chosen: filter.person,
      options: optionsOf(items.map((item) => item.user_id), personName),
      onChange: (person: string[]) => setFilter({ person }),
    },
    {
      key: 'wallet', label: t('assets.wallet'), Icon: Landmark, chosen: filter.wallet,
      options: optionsOf(items.flatMap(walletsOf), (value) => value || t('assets.noWallet')),
      onChange: (wallet: string[]) => setFilter({ wallet }),
    },
    {
      key: 'class', label: t('investments.colClass'), Icon: Layers, chosen: filter.assetClass,
      options: optionsOf(items.map((item) => item.asset_class), (value) => investmentClassName(t, value)),
      onChange: (assetClass: string[]) => setFilter({ assetClass }),
    },
    {
      key: 'currency', label: t('assets.currency'), Icon: Coins, chosen: filter.currency,
      options: optionsOf(items.map((item) => item.currency), (value) => value),
      onChange: (currency: string[]) => setFilter({ currency }),
    },
    {
      key: 'kind', label: t('payouts.kind'), Icon: HandCoins, chosen: filter.kind,
      options: optionsOf(items.map((item) => item.kind), (value) => t(`payouts.kinds.${value}`)),
      onChange: (kind: string[]) => setFilter({ kind }),
    },
  ]
  const periodCount = payoutsBetween(items, range).length
  const columnCount = 4 + (people.length > 1 ? 1 : 0) + (canWrite ? 1 : 0)
  const head = 'text-xs text-muted-foreground'

  return (
    <div>
      <PageHeader
        section={t('nav.groupAnalysis')}
        title={t('payouts.title')}
        action={canWrite && data && (
          <div className="flex flex-wrap gap-2">
            <Button variant="outline" onClick={() => setImporting(true)}>
              <FileUp size={16} aria-hidden="true" />{t('payouts.import')}
            </Button>
            <Button onClick={() => setEditing('new')}>
              <Plus size={16} aria-hidden="true" />{t('payouts.add')}
            </Button>
          </div>
        )}
      />

      {isPending ? (
        <div className="space-y-2" role="status" aria-label={t('common.loading')}>
          {Array.from({ length: 6 }, (_, i) => <Skeleton key={i} className="h-12 w-full rounded-lg" />)}
        </div>
      ) : isError && !data ? (
        <div role="alert" className="flex flex-col items-center gap-3 rounded-xl border border-border bg-card p-8 text-center text-sm">
          <span>{t('payouts.loadError')}</span>
          <Button variant="outline" size="sm" onClick={() => void refetch()}>{t('common.retry')}</Button>
        </div>
      ) : (
        <>
        <PayoutReview
          waiting={data?.to_review ?? []}
          payouts={items}
          personName={people.length > 1 ? personName : null}
          canWrite={canWrite}
        />
        <PayoutPlace
          waiting={data?.to_place ?? []}
          personName={people.length > 1 ? personName : null}
          canWrite={canWrite}
        />
        <Tabs defaultValue="assets" className="gap-4">
          <TabsList variant="line" aria-label={t('stockMarket.views')}>
            <TabsTrigger value="assets" className="flex-none cursor-pointer px-3 after:bg-primary">{t('payouts.assetsTab')}</TabsTrigger>
            <TabsTrigger value="history" className="flex-none cursor-pointer px-3 after:bg-primary">{t('payouts.historyTab')}</TabsTrigger>
          </TabsList>
          <TabsContent value="assets" className="min-w-0">
            <PayoutAssets payouts={items} collection={activeCollection} filter={chosenFilter} onFilter={setFilter} />
          </TabsContent>
          <TabsContent value="history" className="min-w-0">
            {items.length === 0 ? (
              <p className="rounded-xl border border-border bg-card p-8 text-center text-sm text-muted-foreground">{t(collectionId ? 'payouts.emptyCollection' : 'payouts.empty')}</p>
            ) : (
              <div className="space-y-4">
                <PeriodBar
                  period={period}
                  onChange={setPeriod}
                  label={windowName(range)}
                  today={today}
                  first={first}
                  allLabel={t('payouts.allTime')}
                />
                <FilterBar
                  search={filter.search}
                  onSearch={(search) => setFilter({ search })}
                  searchPlaceholder={t('stockMarket.searchPlaceholder')}
                  sections={sections}
                  count={t('payouts.filteredCount', { shown: inPeriod.length, total: periodCount })}
                  onClear={() => setFilter(NO_PAYOUT_FILTER)}
                />

                {inPeriod.length === 0 ? (
                  <p className="rounded-xl border border-border bg-card p-8 text-center text-sm text-muted-foreground">{t('payouts.noMatch')}</p>
                ) : (
                  <>
                    <section aria-labelledby="payouts-received" className="rounded-xl border border-border bg-card p-4 shadow-sm">
                      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
                        <h2 id="payouts-received" className="text-sm font-semibold">{t('payouts.received')}</h2>
                        <p className="text-sm text-muted-foreground">
                          {t('payouts.periodTotal')}{' '}
                          <span className="font-semibold tabular-nums text-foreground">{money(payoutTotal(inPeriod), primary)}</span>
                        </p>
                      </div>
                      <Suspense fallback={<Skeleton className="h-70 w-full" />}>
                        <PayoutChart
                          buckets={buckets}
                          currency={primary}
                          selected={pickedBar?.from ?? null}
                          onSelect={pickBar}
                          tickOf={tickOf}
                          nameOf={windowName}
                          colorOf={colorOf}
                        />
                      </Suspense>
                      <PayoutLegend
                        assets={receivedByAsset(listed)}
                        colorOf={colorOf}
                        money={(value) => money(value, primary)}
                      />
                      {beforeTax && <p className="mt-2 text-xs text-muted-foreground">{t('payouts.beforeTaxNote')}</p>}
                      {unconverted && <p className="mt-2 text-xs text-muted-foreground">{t('payouts.noRate')}</p>}
                    </section>

                    {pickedBar && (
                      <Button variant="outline" size="sm" onClick={() => pickBar(pickedBar.from)}>
                        {windowName(pickedBar)}
                        <X size={14} aria-hidden="true" />
                        <span className="sr-only">{t('transactions.filtersBar.clearSelection')}</span>
                      </Button>
                    )}
                    {listed.length === 0 ? (
                      <p className="rounded-xl border border-border bg-card p-8 text-center text-sm text-muted-foreground">{t('payouts.noMatch')}</p>
                    ) : (
                      <div className="overflow-hidden rounded-xl border border-border bg-card shadow-sm">
                        <Table aria-label={t('payouts.title')}>
                          <TableHeader>
                            <TableRow className="hover:bg-transparent">
                              <TableHead className={`${head} ps-4`}>{t('transactions.date')}</TableHead>
                              <TableHead className={head}>{t('assets.colAsset')}</TableHead>
                              <TableHead className={`${head} hidden sm:table-cell`}>{t('payouts.kind')}</TableHead>
                              {people.length > 1 && <TableHead className={`${head} hidden sm:table-cell`}>{t('payouts.person')}</TableHead>}
                              <TableHead className={`${head} text-end last:pe-4`}>{t('payouts.received')}</TableHead>
                              {canWrite && <TableHead className="w-px pe-4"><span className="sr-only">{t('payouts.actions')}</span></TableHead>}
                            </TableRow>
                          </TableHeader>
                          <TableBody>
                            {groupByMonth(listed.slice(0, limit)).map((group) => (
                              <Fragment key={group.month}>
                                <TableRow className="bg-muted/40 hover:bg-muted/40">
                                  <TableCell colSpan={columnCount} className="px-4 py-2">
                                    <MonthHeading
                                      pressed={picked === `${group.month}-01`}
                                      // The chart's click, for who has no mouse, when there is more than one month to pick from.
                                      onClick={interval === 'monthly' && buckets.length > 1 ? () => pickBar(`${group.month}-01`) : undefined}
                                    >
                                      <span>{named(group.month)}</span>
                                      <span className="tabular-nums">{money(monthTotals.get(group.month) ?? 0, primary)}</span>
                                    </MonthHeading>
                                  </TableCell>
                                </TableRow>
                                {group.items.map((item) => {
                                  const details = [payoutName(item), item.notes].filter(Boolean).join(' · ')
                                  const tax = Number(item.tax)
                                  const wallets = item.wallets?.join(', ')
                                  return (
                                    <TableRow key={item.id}>
                                      <TableCell className="ps-4 tabular-nums text-muted-foreground">
                                        {/* The month's heading has the year already. */}
                                        <span className="sm:hidden">
                                          {new Date(`${item.date}T00:00:00`).toLocaleDateString(dateLocale, { day: '2-digit', month: '2-digit' })}
                                        </span>
                                        <span className="hidden sm:inline">{day(item.date)}</span>
                                      </TableCell>
                                      {/* On a phone the amount has to fit, so the name gives way and the two next columns go under it. */}
                                      <TableCell className="w-full max-w-0 sm:w-auto sm:max-w-64">
                                        <span className="block truncate font-medium">{item.code}</span>
                                        {details && <span className="block truncate text-xs text-muted-foreground">{details}</span>}
                                        <span className="block whitespace-normal text-xs text-muted-foreground sm:hidden">
                                          {[t(`payouts.kinds.${item.kind}`), people.length > 1 && personName(item.user_id), wallets].filter(Boolean).join(' · ')}
                                        </span>
                                      </TableCell>
                                      <TableCell className="hidden sm:table-cell">
                                        <span className="block">{t(`payouts.kinds.${item.kind}`)}</span>
                                        <span className="block text-xs text-muted-foreground">
                                          {investmentClassName(t, item.asset_class)} · {t(`payouts.sources.${item.source}`)}
                                        </span>
                                      </TableCell>
                                      {people.length > 1 && (
                                        <TableCell className="hidden sm:table-cell">
                                          <span className="block">{personName(item.user_id)}</span>
                                          {wallets && <span className="block max-w-40 whitespace-normal text-xs text-muted-foreground">{wallets}</span>}
                                        </TableCell>
                                      )}
                                      <TableCell className="text-end tabular-nums last:pe-4">
                                        <span className="block font-medium">{money(item.amount, item.currency)}</span>
                                        {item.currency !== primary && item.amount_primary != null && (
                                          <span className="block text-xs text-muted-foreground">{money(item.amount_primary, primary)}</span>
                                        )}
                                        {item.before_tax && (
                                          <span className="block text-xs text-muted-foreground">{t('payouts.beforeTax')}</span>
                                        )}
                                        {tax > 0 && (
                                          <span className="block text-xs text-muted-foreground">
                                            {t('payouts.taxWithheld', { amount: money(tax, item.currency) })}
                                          </span>
                                        )}
                                      </TableCell>
                                      {canWrite && (
                                        <TableCell className="pe-4">
                                          <div className="flex justify-end gap-1">
                                            {item.source === 'manual' && (
                                              <Hint label={t('common.edit')}>
                                                <Button variant="ghost" size="icon-sm" aria-label={`${t('common.edit')}: ${item.code}`} onClick={() => setEditing(item)}>
                                                  <Pencil size={14} aria-hidden="true" />
                                                </Button>
                                              </Hint>
                                            )}
                                            <Hint label={t('common.delete')}>
                                              <Button variant="ghost" size="icon-sm" aria-label={`${t('common.delete')}: ${item.code}`} onClick={() => setDeleting(item)}>
                                                <Trash2 size={14} aria-hidden="true" />
                                              </Button>
                                            </Hint>
                                          </div>
                                        </TableCell>
                                      )}
                                    </TableRow>
                                  )
                                })}
                              </Fragment>
                            ))}
                          </TableBody>
                        </Table>
                        {listed.length > limit && (
                          <div className="border-t border-border p-2 text-center">
                            <Button variant="ghost" size="sm" onClick={() => setLimit(limit + PAGE_SIZE)}>{t('common.showMore', { count: Math.min(PAGE_SIZE, listed.length - limit) })}</Button>
                          </div>
                        )}
                      </div>
                    )}
                  </>
                )}
              </div>
            )}
          </TabsContent>
        </Tabs>
        </>
      )}

      {data && (
        <>
          <PayoutDialog
            payout={editing}
            people={people}
            currentUserId={user?.id ?? ''}
            primaryCurrency={primary}
            onClose={() => setEditing(null)}
          />
          <PayoutImportDialog open={importing} people={people} onClose={() => setImporting(false)} />
        </>
      )}
      <Dialog open={!!deleting} onOpenChange={(open) => !open && setDeleting(null)}>
        <DialogContent className="sm:max-w-md">
          {deleting && (
            <>
              <DialogHeader>
                <DialogTitle>{t('payouts.deleteTitle')}</DialogTitle>
                <DialogDescription>
                  {deleting.code} · {day(deleting.date)} · {money(deleting.amount, deleting.currency)}
                  {deleting.source !== 'manual' && <span className="mt-2 block">{t(deleting.source === 'bank' ? 'payouts.deleteBankHint' : 'payouts.deleteImportedHint')}</span>}
                </DialogDescription>
              </DialogHeader>
              <DialogFooter>
                <Button variant="outline" onClick={() => setDeleting(null)}>{t('common.cancel')}</Button>
                <Button variant="destructive" disabled={removal.isPending} onClick={() => removal.mutate(deleting)}>
                  {t('common.delete')}
                </Button>
              </DialogFooter>
            </>
          )}
        </DialogContent>
      </Dialog>
    </div>
  )
}
