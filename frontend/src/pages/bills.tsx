// Bills to pay and to receive (ADR F0019): the month's recurring occurrences
// and one-off bills, what was paid toward each, and what is late.
import { useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import {
  Activity, CalendarCheck, ChevronDown, ChevronRight, Layers, CalendarClock, CalendarX2, Check, CreditCard, Link2, MoreHorizontal, Pencil, Plus, RotateCcw, SkipForward, Trash2, Undo2, UserRound, Users,
} from 'lucide-react'
import { toast } from 'sonner'

import { FilterBar, type FilterSection } from '@/components/filter-bar'
import { BillCategoryParts } from '@/components/bill-category-parts'
import { BillDetailDialog, BillFormDialog, BillLinkDialog, BillPayDialog } from '@/components/bill-dialogs'
import { MonthStepper } from '@/components/month-stepper'
import { PageHeader } from '@/components/page-header'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { Skeleton } from '@/components/ui/skeleton'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Hint } from '@/components/ui/tooltip'
import { useAuth } from '@/contexts/auth-context'
import { useWorkspace } from '@/contexts/workspace-context'
import { useDateLocale, useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import {
  BILL_SITUATIONS, BILL_SOURCES, DIRECTION_LOOK, NOBODY, billError, billsApi, countedParts, installmentLabel, moneyContext, payeesOf,
  queryBills, rememberPeople, rememberSources, rememberedPeople, rememberedSources, totalsOf,
  type Bill, type BillDirection, type BillFilter, type BillQuery,
} from '@/lib/bills'
import { localDateString } from '@/lib/date-utils'
import { formatCurrency, ltrAmount } from '@/lib/format'

const SOURCE_KEY: Record<Bill['source'], string> = {
  recurring: 'bills.recurring',
  one_off: 'bills.oneOff',
  card: 'bills.card.kind',
  category: 'bills.category.kind',
}

const STATUS_LOOK: Record<string, string> = {
  paid: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-500/15 dark:text-emerald-300',
  partial: 'bg-amber-100 text-amber-900 dark:bg-amber-500/15 dark:text-amber-300',
  scheduled: 'bg-sky-100 text-sky-900 dark:bg-sky-500/15 dark:text-sky-300',
  open: 'bg-muted text-foreground',
  skipped: 'bg-muted text-muted-foreground',
  overdue: 'bg-rose-100 text-rose-800 dark:bg-rose-500/15 dark:text-rose-300',
}

/** An amount with its sign and colour: minus and red going out, plus and green coming in; zero plain. */
function Signed({ value, currency, direction, className = '' }: {
  value: number
  currency: string
  direction: BillDirection
  className?: string
}) {
  const locale = useDisplayLocale()
  const { mask } = usePrivacyMode()
  const look = DIRECTION_LOOK[direction]
  const shown = Math.abs(value) >= 0.005
  return (
    <span className={`tabular-nums ${shown ? look.text : ''} ${className}`}>
      {mask(ltrAmount(`${shown ? look.sign : ''}${formatCurrency(Math.abs(value), currency, locale)}`))}
    </span>
  )
}

function SummaryCard({ label, done, total, currency, doneKey, direction }: {
  label: string
  done: number
  total: number
  currency: string
  doneKey: string
  direction: BillDirection
}) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const { mask } = usePrivacyMode()
  const share = total > 0 ? Math.min(100, Math.round((done / total) * 100)) : 0
  return (
    <div className="rounded-xl border bg-card p-4">
      <p className="text-xs font-medium text-muted-foreground">{label}</p>
      <p className="mt-1 text-xl font-semibold">
        <Signed value={Math.max(total - done, 0)} currency={currency} direction={direction} />
      </p>
      <div className="mt-3 h-1.5 overflow-hidden rounded-full bg-muted" aria-hidden="true">
        <div className={`h-full rounded-full ${DIRECTION_LOOK[direction].bar}`} style={{ width: `${share}%` }} />
      </div>
      <p className="mt-1.5 text-xs text-muted-foreground">
        {t(doneKey, {
          done: mask(formatCurrency(done, currency, locale)),
          total: mask(formatCurrency(total, currency, locale)),
        })}
      </p>
    </div>
  )
}

export default function BillsPage() {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const dateLocale = useDateLocale()
  const { mask } = usePrivacyMode()
  const { user } = useAuth()
  const { canWrite, current } = useWorkspace()
  const workspaceId = current?.id
  const queryClient = useQueryClient()

  // Every filter lives in the address, so a reload or a shared link keeps it.
  const [params, setParams] = useSearchParams()
  // The sources chosen on the last visit; a link that names its own wins.
  const [savedSources, setSavedSources] = useState(rememberedSources)
  // The people chosen on the last visit, kept per workspace.
  const [savedPeople, setSavedPeople] = useState(() => rememberedPeople(workspaceId))
  const month = /^\d{4}-\d{2}$/.test(params.get('month') ?? '') ? params.get('month') as string : localDateString().slice(0, 7)
  const direction = params.get('type')
  const query: BillQuery = {
    direction: direction === 'pay' || direction === 'receive' ? direction : 'all',
    search: params.get('q') ?? '',
    situations: params.getAll('status'),
    people: params.has('who') ? params.getAll('who').filter(Boolean) : savedPeople,
    payees: params.getAll('payee'),
    // A link that names sources wins; otherwise the last visit's choice.
    sources: params.has('source') ? params.getAll('source').filter(Boolean) : savedSources,
  }
  const update = (change: (next: URLSearchParams) => void) => {
    const next = new URLSearchParams(params)
    change(next)
    setParams(next, { replace: true })
  }
  const setOne = (key: string, value: string | null) => update((next) => {
    if (value) next.set(key, value)
    else next.delete(key)
  })
  const setMany = (key: string) => (values: string[]) => update((next) => {
    next.delete(key)
    values.forEach((value) => next.append(key, value))
  })
  const filter = query.direction
  const [editing, setEditing] = useState<Bill | 'new' | null>(null)
  const [detail, setDetail] = useState<Bill | null>(null)
  const [paying, setPaying] = useState<Bill | null>(null)
  const [linking, setLinking] = useState<Bill | null>(null)
  const [deleting, setDeleting] = useState<Bill | null>(null)
  // The category lines opened to show their purchases (ADR F0030).
  const [expanded, setExpanded] = useState<Set<string>>(() => new Set())
  const toggle = (key: string) => setExpanded((current) => {
    const next = new Set(current)
    if (next.has(key)) next.delete(key)
    else next.add(key)
    return next
  })

  const { data, isLoading } = useQuery({
    queryKey: ['bills', month],
    queryFn: () => billsApi.list(month),
    // Built from recurring items, transactions and sync, all changed on other
    // pages: read it again on every visit rather than keep the app's five minutes.
    staleTime: 0,
  })
  // eslint-disable-next-line react-hooks/exhaustive-deps -- the query is rebuilt from the address each render
  const items = useMemo(() => queryBills(data?.items ?? [], query), [data, params, savedSources, savedPeople])
  const people = data?.people ?? []
  const nameOf = (userId: string | null) => people.find((person) => person.user_id === userId)?.name
  const money = (value: string | number, currency: string) => mask(formatCurrency(Number(value), currency, locale))
  const day = (iso: string) =>
    new Date(`${iso}T12:00:00`).toLocaleDateString(dateLocale, { day: '2-digit', month: 'short' })
  const primary = user?.preferences?.currency_display ?? 'BRL'
  // The cards follow the filters, in one currency: the person's own when the month has it.
  const currency = data?.totals.find((total) => total.currency === primary)?.currency
    ?? data?.totals[0]?.currency ?? primary
  const totals = [totalsOf(items, data?.month ?? `${month}-01`, currency)]
  const overdueCount = items.filter((bill) => bill.overdue).length
  const filtering = !!query.search.trim()
    || query.situations.length + query.people.length + query.payees.length + query.sources.length > 0
  const setPeople = (values: string[]) => {
    rememberPeople(workspaceId, values)
    setSavedPeople(values)
    update((next) => next.delete('who'))
  }
  const setSources = (values: string[]) => {
    rememberSources(values)
    setSavedSources(values)
    update((next) => next.delete('source'))
  }

  const sections: FilterSection[] = [
    {
      key: 'status',
      label: t('bills.filters.status'),
      Icon: Activity,
      // With both directions shown, the words say either; on one tab, that tab's.
      options: BILL_SITUATIONS.map((value) => ({
        value,
        name: t(`bills.status.${value}`, filter === 'all' ? { context: 'any' } : moneyContext(filter)),
      })),
      chosen: query.situations,
      onChange: setMany('status'),
    },
    {
      key: 'who',
      label: t('bills.filters.responsible'),
      Icon: UserRound,
      options: [
        ...people.map((person) => ({ value: person.user_id, name: person.name })),
        { value: NOBODY, name: t('bills.filters.nobody') },
      ],
      chosen: query.people,
      onChange: setPeople,
    },
    {
      key: 'payee',
      label: t('nav.payees'),
      Icon: Users,
      options: payeesOf(data?.items ?? []),
      chosen: query.payees,
      onChange: setMany('payee'),
    },
    {
      key: 'source',
      label: t('bills.filters.source'),
      Icon: Layers,
      options: BILL_SOURCES.map((value) => ({ value, name: t(SOURCE_KEY[value]) })),
      chosen: query.sources,
      onChange: setSources,
    },
  ]

  const refresh = () => queryClient.invalidateQueries({ queryKey: ['bills'] })
  const act = useMutation({
    mutationFn: async ({ run }: { run: () => Promise<void>; done: string }) => run(),
    onSuccess: async (_, { done }) => {
      await refresh()
      toast.success(done)
    },
    onError: (error) => toast.error(billError(error, t)),
  })

  const statusLabel = (bill: Bill) => {
    if (bill.overdue) return { look: STATUS_LOOK.overdue, text: t('bills.status.overdue') }
    return { look: STATUS_LOOK[bill.status], text: t(`bills.status.${bill.status}`, moneyContext(bill.direction)) }
  }

  return (
    <div>
      <PageHeader
        section={t('nav.groupAccounts')}
        title={t('bills.title')}
        action={canWrite && (
          <Button onClick={() => setEditing('new')}>
            <Plus size={16} aria-hidden="true" />{t('bills.add')}
          </Button>
        )}
      />

      <div className="mb-4 flex flex-wrap items-center gap-3">
        <MonthStepper value={month} onChange={(value) => setOne('month', value)} locale={locale} />
        <Tabs value={filter} onValueChange={(value) => setOne('type', (value as BillFilter) === 'all' ? null : value)}>
          <TabsList>
            <TabsTrigger value="all">{t('bills.filter.all')}</TabsTrigger>
            <TabsTrigger value="pay">{t('bills.filter.pay')}</TabsTrigger>
            <TabsTrigger value="receive">{t('bills.filter.receive')}</TabsTrigger>
          </TabsList>
        </Tabs>
      </div>

      <div className="mb-6 grid gap-3 sm:grid-cols-3">
        {totals.slice(0, 1).map((total) => (
          <SummaryCard
            key={`pay-${total.currency}`}
            label={t('bills.summary.toPay')}
            done={Number(total.paid)}
            total={Number(total.to_pay)}
            currency={total.currency}
            doneKey="bills.summary.paidOf"
            direction="pay"
          />
        ))}
        {totals.slice(0, 1).map((total) => (
          <SummaryCard
            key={`receive-${total.currency}`}
            label={t('bills.summary.toReceive')}
            done={Number(total.received)}
            total={Number(total.to_receive)}
            currency={total.currency}
            doneKey="bills.summary.receivedOf"
            direction="receive"
          />
        ))}
        <div className="rounded-xl border bg-card p-4">
          <p className="text-xs font-medium text-muted-foreground">{t('bills.summary.overdue')}</p>
          <p className={`mt-1 text-xl font-semibold tabular-nums ${overdueCount ? 'text-rose-700 dark:text-rose-400' : ''}`}>
            {overdueCount}
          </p>
          <p className="mt-1.5 text-xs text-muted-foreground">{t('bills.summary.overdueHint')}</p>
        </div>
      </div>

      <div className="mb-4">
        <FilterBar
          search={query.search}
          onSearch={(search) => setOne('q', search || null)}
          searchPlaceholder={t('bills.filters.search')}
          sections={sections}
          count={t('bills.filters.count', { shown: items.length, total: data?.items.length ?? 0 })}
          onClear={() => {
            rememberSources([])
            setSavedSources([])
            rememberPeople(workspaceId, [])
            setSavedPeople([])
            update((next) => ['q', 'status', 'who', 'payee', 'source'].forEach((key) => next.delete(key)))
          }}
        />
      </div>

      {isLoading ? (
        <div className="space-y-2">{[0, 1, 2].map((n) => <Skeleton key={n} className="h-16 w-full" />)}</div>
      ) : items.length === 0 ? (
        <div className="rounded-xl border border-dashed p-10 text-center">
          <CalendarCheck className="mx-auto mb-3 text-muted-foreground" size={28} aria-hidden="true" />
          <p className="font-medium">{filtering ? t('bills.filters.noMatch') : t('bills.empty')}</p>
          {!filtering && <p className="mt-1 text-sm text-muted-foreground">{t('bills.emptyHint')}</p>}
        </div>
      ) : (
        <ul className="divide-y rounded-xl border bg-card" aria-label={t('bills.title')}>
          {items.map((bill) => {
            const status = statusLabel(bill)
            const open = bill.status === 'open' || bill.status === 'partial'
            const responsible = nameOf(bill.responsible_user_id)
            const installment = installmentLabel(bill)
            const byCategory = bill.source === 'category'
            const isOpen = byCategory && expanded.has(bill.key)
            const partsId = `bill-parts-${bill.key.replace(/[^a-zA-Z0-9-]/g, '-')}`
            const title = byCategory && bill.payee_name ? `${bill.payee_name} · ${bill.description}` : bill.description
            return (
              // On a phone the date, the amount and the menu share the first line,
              // and the rest takes the whole width under them.
              <li key={bill.key} className="flex flex-wrap items-start gap-x-3 gap-y-1 px-4 py-3 sm:flex-nowrap">
                <div className="flex-1 pt-0.5 text-sm tabular-nums text-muted-foreground sm:w-14 sm:flex-none">{day(bill.due_date)}</div>
                <div className="order-last min-w-0 basis-full sm:order-none sm:flex-1">
                  <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                    {bill.source === 'card' && bill.account_id ? (
                      <Link
                        to={`/accounts/${bill.account_id}`}
                        className="inline-flex items-center gap-1 font-medium underline-offset-4 hover:underline max-sm:min-h-11"
                      >
                        <CreditCard size={14} aria-hidden="true" className="shrink-0 text-muted-foreground" />
                        {bill.description}
                      </Link>
                    ) : byCategory ? (
                      <button
                        type="button"
                        aria-expanded={isOpen}
                        aria-controls={partsId}
                        aria-label={t(isOpen ? 'bills.category.collapse' : 'bills.category.expand', { name: title })}
                        className="inline-flex items-center gap-1 rounded text-start font-medium hover:underline underline-offset-4 max-sm:min-h-11 max-sm:w-full"
                        onClick={() => toggle(bill.key)}
                      >
                        {isOpen
                          ? <ChevronDown size={14} aria-hidden="true" className="shrink-0 text-muted-foreground" />
                          : <ChevronRight size={14} aria-hidden="true" className="shrink-0 text-muted-foreground" />}
                        {title}
                      </button>
                    ) : (
                      <span className="font-medium">{bill.description}</span>
                    )}
                    {installment && (
                      <span className="rounded-full border px-2 py-0.5 text-xs font-medium tabular-nums text-muted-foreground">
                        <span className="sr-only">{t('bills.installment.badge')} </span>
                        {installment}
                      </span>
                    )}
                    <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${status.look}`}>{status.text}</span>
                    {bill.period_open && (bill.status === 'open' || bill.status === 'partial') && (
                      <span className="rounded-full border px-2 py-0.5 text-xs font-medium text-muted-foreground">
                        {t('bills.category.open')}
                      </span>
                    )}
                    {bill.card_open && (
                      <span className="rounded-full border px-2 py-0.5 text-xs font-medium text-muted-foreground">
                        {t('bills.card.open')}
                      </span>
                    )}
                  </div>
                  <p className="mt-0.5 text-xs text-muted-foreground">
                    {[
                      t(bill.direction === 'receive' ? 'bills.kindReceive' : 'bills.kindPay'),
                      !byCategory && bill.payee_name,
                      t(SOURCE_KEY[bill.source]),
                      bill.on_card && t('bills.card.onCard', { name: bill.on_card }),
                      byCategory && bill.card_name && t('bills.card.onCard', { name: bill.card_name }),
                      byCategory && t('bills.category.purchases', { count: countedParts(bill).length }),
                      responsible && t('bills.lookedAfterBy', { name: responsible }),
                    ].filter(Boolean).join(' · ')}
                  </p>
                  {bill.payments.length > 0 && (
                    <ul className="mt-1 space-y-0.5">
                      {bill.payments.map((payment, index) => (
                        <li key={payment.id ?? `${payment.transaction_id}-${index}`} className="flex items-center gap-1 text-xs text-muted-foreground">
                          {payment.scheduled ? (
                            <CalendarClock size={12} aria-hidden="true" className="shrink-0 text-sky-700 dark:text-sky-400" />
                          ) : (
                            <Check size={12} aria-hidden="true" className="shrink-0 text-emerald-700 dark:text-emerald-400" />
                          )}
                          <span className="min-w-0 truncate">
                            {t(payment.scheduled ? 'bills.scheduledOn' : 'bills.paidOn', { amount: money(payment.amount, bill.currency), date: day(payment.paid_on) })}
                            {payment.transaction_description && ` · ${payment.transaction_description}`}
                            {payment.automatic && ` · ${t('bills.automatic')}`}
                          </span>
                          {canWrite && payment.id && (
                            <Hint label={t('bills.undoPayment', moneyContext(bill.direction))}>
                              <button
                                type="button"
                                aria-label={t('bills.undoPayment', moneyContext(bill.direction))}
                                className="shrink-0 rounded p-0.5 hover:bg-muted hover:text-foreground max-sm:p-4"
                                onClick={() => act.mutate({
                                  run: () => billsApi.removePayment(payment.id as string),
                                  done: t('bills.undone', moneyContext(bill.direction)),
                                })}
                              >
                                <Undo2 size={12} aria-hidden="true" />
                              </button>
                            </Hint>
                          )}
                        </li>
                      ))}
                    </ul>
                  )}
                  {isOpen && (
                    <BillCategoryParts
                      bill={bill}
                      id={partsId}
                      onReceive={canWrite && open ? () => setPaying(bill) : undefined}
                    />
                  )}
                </div>
                <div className="shrink-0 text-right">
                  <p className="font-medium">
                    <Signed value={Number(bill.amount)} currency={bill.currency} direction={bill.direction} />
                  </p>
                  {bill.status === 'partial' && (
                    <p className="text-xs text-muted-foreground">
                      {t('bills.left', { amount: money(bill.remaining, bill.currency) })}
                    </p>
                  )}
                </div>
                {/* A card's bill has no actions here; the gap keeps the amounts aligned. */}
                {canWrite && bill.source === 'card' && <span className="w-[26px] shrink-0" aria-hidden="true" />}
                {canWrite && bill.source !== 'card' && (
                  <DropdownMenu>
                    <Hint label={t('bills.actions')}>
                      <DropdownMenuTrigger asChild>
                        <button
                          type="button"
                          aria-label={t('bills.actionsFor', { name: bill.description })}
                          className="rounded-lg p-1 text-muted-foreground transition-colors hover:bg-muted hover:text-foreground max-sm:-m-[9px] max-sm:p-[13px]"
                        >
                          <MoreHorizontal size={18} aria-hidden="true" />
                        </button>
                      </DropdownMenuTrigger>
                    </Hint>
                    <DropdownMenuContent align="end">
                      {open && (
                        <DropdownMenuItem onSelect={() => setPaying(bill)}>
                          <Check size={14} aria-hidden="true" />{t('bills.markPaid', moneyContext(bill.direction))}
                        </DropdownMenuItem>
                      )}
                      {open && (
                        <DropdownMenuItem onSelect={() => setLinking(bill)}>
                          <Link2 size={14} aria-hidden="true" />{t('bills.link.title')}
                        </DropdownMenuItem>
                      )}
                      {bill.source === 'recurring' && bill.status === 'open' && (
                        <DropdownMenuItem
                          onSelect={() => act.mutate({
                            run: () => billsApi.skip(bill.recurring_id as string, bill.due_date),
                            done: t('bills.skipped'),
                          })}
                        >
                          <SkipForward size={14} aria-hidden="true" />{t('bills.skip')}
                        </DropdownMenuItem>
                      )}
                      {bill.status === 'skipped' && (
                        <DropdownMenuItem
                          onSelect={() => act.mutate({
                            run: () => billsApi.unskip(bill.recurring_id as string, bill.due_date),
                            done: t('bills.unskipped'),
                          })}
                        >
                          <RotateCcw size={14} aria-hidden="true" />{t('bills.unskip')}
                        </DropdownMenuItem>
                      )}
                      <DropdownMenuSeparator />
                      {byCategory ? (
                        <DropdownMenuItem asChild>
                          <Link to="/categories">
                            <Pencil size={14} aria-hidden="true" />{t('bills.category.settings')}
                          </Link>
                        </DropdownMenuItem>
                      ) : bill.source === 'recurring' ? (
                        <DropdownMenuItem onSelect={() => setDetail(bill)}>
                          <UserRound size={14} aria-hidden="true" />{t('bills.detail.title')}
                        </DropdownMenuItem>
                      ) : (
                        <>
                          <DropdownMenuItem onSelect={() => setEditing(bill)}>
                            <Pencil size={14} aria-hidden="true" />{t('bills.edit')}
                          </DropdownMenuItem>
                          <DropdownMenuItem onSelect={() => setDeleting(bill)}>
                            <Trash2 size={14} aria-hidden="true" />{t('bills.delete')}
                          </DropdownMenuItem>
                        </>
                      )}
                    </DropdownMenuContent>
                  </DropdownMenu>
                )}
              </li>
            )
          })}
        </ul>
      )}
      {overdueCount > 0 && (
        <p className="mt-3 flex items-center gap-1.5 text-xs text-muted-foreground">
          <CalendarX2 size={14} aria-hidden="true" />{t('bills.overdueNote')}
        </p>
      )}

      <BillFormDialog bill={editing} people={people} primaryCurrency={primary} onClose={() => setEditing(null)} />
      <BillDetailDialog bill={detail} people={people} onClose={() => setDetail(null)} />
      <BillPayDialog bill={paying} onClose={() => setPaying(null)} />
      <BillLinkDialog bill={linking} bills={data?.items ?? []} onClose={() => setLinking(null)} />
      <Dialog open={!!deleting} onOpenChange={(open) => !open && setDeleting(null)}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>{t('bills.deleteTitle')}</DialogTitle>
            <DialogDescription>{t('bills.deleteText', { name: deleting?.description ?? '' })}</DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setDeleting(null)}>{t('common.cancel')}</Button>
            <Button
              variant="destructive"
              disabled={act.isPending}
              onClick={() => {
                const target = deleting
                setDeleting(null)
                if (target?.bill_id) {
                  act.mutate({ run: () => billsApi.remove(target.bill_id as string), done: t('bills.deleted') })
                }
              }}
            >
              {t('bills.delete')}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}
