// Dialogs of the bills page (ADR F0019): a one-off bill, who looks after a
// recurring one, marking one paid by hand, and paying several with one
// transaction.
import { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'

import { CurrencySelect } from '@/components/currency-select'
import { PayeeSelect } from '@/components/payee-select'
import { Button } from '@/components/ui/button'
import { DatePickerInput } from '@/components/ui/date-picker-input'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { WhenLocaleSettled } from '@/components/when-locale-settled'
import { useWorkspace } from '@/contexts/workspace-context'
import { useDateLocale, useDisplayLocale } from '@/hooks/use-display-locale'
import {
  billError, billsApi, moneyContext, payableTogether, readInstallment, shareOut, targetOf,
  type Bill, type BillCandidate, type BillDirection, type BillDraft, type BillPerson,
} from '@/lib/bills'
import { payees as payeesApi } from '@/lib/api'
import { localDateString } from '@/lib/date-utils'
import { readAmount, unreadableAmount } from '@/lib/amount-bounds'
import { formatAmountInput, formatCurrency } from '@/lib/format'

const NONE = '__none__'
const DIALOG = 'max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-md'
const ERROR_TEXT = 'text-rose-700 dark:text-rose-400'
// Money keeps two decimals, as Numeric(15, 2) does, and a bill or payment is never zero.
const MONEY = { places: 2, min: 0.01 }

function useRefresh() {
  const queryClient = useQueryClient()
  return () => queryClient.invalidateQueries({ queryKey: ['bills'] })
}

function PersonSelect({ id, people, value, onChange }: {
  id: string
  people: BillPerson[]
  value: string | null
  onChange: (value: string | null) => void
}) {
  const { t } = useTranslation()
  return (
    <Select value={value ?? NONE} onValueChange={(next) => onChange(next === NONE ? null : next)}>
      <SelectTrigger id={id} className="w-full"><SelectValue /></SelectTrigger>
      <SelectContent>
        <SelectItem value={NONE}>{t('bills.form.none')}</SelectItem>
        {people.map((person) => (
          <SelectItem key={person.user_id} value={person.user_id}>{person.name}</SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}

/** The payee on the other side, picked from the workspace's people, or created here. */
function PayeeField({ id, direction, value, onChange }: {
  id: string
  direction: BillDirection
  value: string | null
  onChange: (value: string | null) => void
}) {
  const { t } = useTranslation()
  // Payees are a module of their own; with it off there is no list to pick from.
  const on = useWorkspace().hasModule('payees')
  const { data: payees = [] } = useQuery({ queryKey: ['payees'], queryFn: payeesApi.list, enabled: on })
  if (!on) return null
  return (
    <div className="space-y-2">
      <Label id={`${id}-label`} htmlFor={id}>
        {direction === 'receive' ? t('bills.form.fromWhom') : t('bills.form.toWhom')}
      </Label>
      <PayeeSelect
        id={id}
        labelledBy={`${id}-label`}
        value={value ?? ''}
        onChange={(next) => onChange(next || null)}
        payees={payees}
        creatable
      />
    </div>
  )
}

// --- A one-off bill ----------------------------------------------------------

interface BillFormDialogProps {
  /** A one-off bill to change, or 'new'. */
  bill: Bill | 'new' | null
  /** What a new bill starts from. */
  draft?: BillDraft | null
  people: BillPerson[]
  primaryCurrency: string
  onClose: () => void
}

export function BillFormDialog({ bill, ...props }: BillFormDialogProps) {
  return (
    <Dialog open={!!bill} onOpenChange={(open) => !open && props.onClose()}>
      <DialogContent className={DIALOG}>
        {bill && (
          <WhenLocaleSettled>
            <BillForm key={bill === 'new' ? 'new' : bill.key} bill={bill === 'new' ? null : bill} {...props} />
          </WhenLocaleSettled>
        )}
      </DialogContent>
    </Dialog>
  )
}

function BillForm({ bill, draft, people, primaryCurrency, onClose }: Omit<BillFormDialogProps, 'bill'> & { bill: Bill | null }) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const refresh = useRefresh()
  const seed = bill ?? draft ?? null
  const [description, setDescription] = useState(seed?.description ?? '')
  const [payeeId, setPayeeId] = useState<string | null>(seed?.payee_id ?? null)
  const [direction, setDirection] = useState<BillDirection>(seed?.direction ?? 'pay')
  const [amountText, setAmountText] = useState(seed ? formatAmountInput(Number(seed.amount), locale, 2, 2) : '')
  const [currency, setCurrency] = useState(seed?.currency ?? primaryCurrency)
  const [dueDate, setDueDate] = useState(seed?.due_date ?? localDateString())
  const fromTransaction = !bill ? draft?.transaction_id : undefined
  const [paidByIt, setPaidByIt] = useState(!!fromTransaction)
  const [responsible, setResponsible] = useState<string | null>(bill?.responsible_user_id ?? null)
  const [notes, setNotes] = useState(bill?.notes ?? '')

  const amount = readAmount(amountText, locale, MONEY)
  const amountInvalid = unreadableAmount(amountText, locale, MONEY)
  const ready = description.trim() !== '' && amount != null && !amountInvalid && !!dueDate

  const mutation = useMutation({
    mutationFn: () => {
      const input = {
        description: description.trim(),
        payee_id: payeeId,
        direction,
        amount: (amount ?? 0).toFixed(2),
        currency,
        due_date: dueDate,
        account_id: seed?.account_id ?? null,
        category_id: seed?.category_id ?? null,
        responsible_user_id: responsible,
        notes: notes.trim() || null,
      }
      if (bill?.bill_id) return billsApi.update(bill.bill_id, input)
      return billsApi.create(input).then(async (id) => {
        if (!fromTransaction || !paidByIt) return
        try {
          await billsApi.pay({ transaction_id: fromTransaction, allocations: [{ target: { bill_id: id } }] })
        } catch (error) {
          // The bill is saved either way: say what is left to do rather than lose it.
          toast.error(billError(error, t))
        }
      })
    },
    onSuccess: async () => {
      await refresh()
      toast.success(t('bills.form.saved'))
      onClose()
    },
    onError: (error) => toast.error(billError(error, t)),
  })

  return (
    <>
      <DialogHeader>
        <DialogTitle>{bill ? t('bills.edit') : fromTransaction ? t('bills.fromTransaction.title') : t('bills.add')}</DialogTitle>
        <DialogDescription>{t('bills.form.hint')}</DialogDescription>
      </DialogHeader>
      <form
        className="min-w-0 space-y-4"
        onSubmit={(event) => {
          event.preventDefault()
          if (ready) mutation.mutate()
        }}
      >
        <div className="space-y-2">
          <Label htmlFor="bill-description">{t('bills.form.description')}</Label>
          <Input id="bill-description" maxLength={500} value={description} onChange={(e) => setDescription(e.target.value)} />
        </div>
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-2">
            <Label htmlFor="bill-direction">{t('bills.form.direction')}</Label>
            <Select value={direction} onValueChange={(value) => setDirection(value as BillDirection)}>
              <SelectTrigger id="bill-direction" className="w-full"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value="pay">{t('bills.filter.pay')}</SelectItem>
                <SelectItem value="receive">{t('bills.filter.receive')}</SelectItem>
              </SelectContent>
            </Select>
          </div>
          <PayeeField id="bill-payee" direction={direction} value={payeeId} onChange={setPayeeId} />
          <div className="space-y-2">
            <Label htmlFor="bill-amount">{t('bills.form.amount')}</Label>
            <Input
              id="bill-amount"
              inputMode="decimal"
              autoComplete="off"
              value={amountText}
              aria-invalid={amountInvalid || undefined}
              aria-describedby="bill-amount-note"
              onChange={(e) => setAmountText(e.target.value)}
            />
          </div>
          <div className="space-y-2">
            <Label htmlFor="bill-currency">{t('bills.form.currency')}</Label>
            <CurrencySelect id="bill-currency" value={currency} onChange={setCurrency} compact />
          </div>
        </div>
        <p id="bill-amount-note" aria-live="polite" className="min-h-4 text-xs">
          {amountInvalid && (
            <span className={ERROR_TEXT}>{t('common.invalidAmount', { example: formatAmountInput(1234.5, locale, 2, 2) })}</span>
          )}
        </p>
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-2">
            <Label id="bill-due-label" htmlFor="bill-due">{t('bills.form.dueDate')}</Label>
            <DatePickerInput id="bill-due" labelledBy="bill-due-label" value={dueDate} onChange={setDueDate} className="w-full" />
          </div>
          {people.length > 1 && (
            <div className="space-y-2">
              <Label htmlFor="bill-responsible">{t('bills.form.responsible')}</Label>
              <PersonSelect id="bill-responsible" people={people} value={responsible} onChange={setResponsible} />
            </div>
          )}
        </div>
        <div className="space-y-2">
          <Label htmlFor="bill-notes">{t('bills.form.notes')}</Label>
          <Input id="bill-notes" maxLength={500} value={notes} onChange={(e) => setNotes(e.target.value)} />
        </div>
        {fromTransaction && (
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              className="h-4 w-4 rounded border-border accent-primary"
              checked={paidByIt}
              onChange={(e) => setPaidByIt(e.target.checked)}
            />
            {t('bills.fromTransaction.paidByIt', moneyContext(direction))}
          </label>
        )}
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onClose}>{t('common.cancel')}</Button>
          <Button type="submit" disabled={!ready || mutation.isPending}>
            {mutation.isPending ? t('common.loading') : t('common.save')}
          </Button>
        </DialogFooter>
      </form>
    </>
  )
}

// --- Who looks after a recurring one ----------------------------------------

export function BillDetailDialog({ bill, people, onClose }: {
  bill: Bill | null
  people: BillPerson[]
  onClose: () => void
}) {
  return (
    <Dialog open={!!bill} onOpenChange={(open) => !open && onClose()}>
      <DialogContent className={DIALOG}>
        {bill && <DetailForm key={bill.key} bill={bill} people={people} onClose={onClose} />}
      </DialogContent>
    </Dialog>
  )
}

function DetailForm({ bill, people, onClose }: { bill: Bill; people: BillPerson[]; onClose: () => void }) {
  const { t } = useTranslation()
  const refresh = useRefresh()
  const [payeeId, setPayeeId] = useState<string | null>(bill.payee_id)
  const [responsible, setResponsible] = useState<string | null>(bill.responsible_user_id)
  const [numberText, setNumberText] = useState(bill.installment_number?.toString() ?? '')
  const [totalText, setTotalText] = useState(bill.installment_total?.toString() ?? '')
  const installment = readInstallment(numberText, totalText, bill.due_date)
  const mutation = useMutation({
    mutationFn: () => billsApi.setDetail(bill.recurring_id as string, {
      payee_id: payeeId,
      responsible_user_id: responsible,
      installment: installment?.installment ?? null,
    }),
    onSuccess: async () => {
      await refresh()
      toast.success(t('bills.form.saved'))
      onClose()
    },
    onError: (error) => toast.error(billError(error, t)),
  })
  return (
    <>
      <DialogHeader>
        <DialogTitle>{bill.description}</DialogTitle>
        <DialogDescription>{t('bills.detail.hint')}</DialogDescription>
      </DialogHeader>
      <form className="min-w-0 space-y-4" onSubmit={(event) => { event.preventDefault(); if (installment) mutation.mutate() }}>
        <PayeeField id="bill-detail-payee" direction={bill.direction} value={payeeId} onChange={setPayeeId} />
        <div className="space-y-2">
          <Label htmlFor="bill-detail-responsible">{t('bills.form.responsible')}</Label>
          <PersonSelect id="bill-detail-responsible" people={people} value={responsible} onChange={setResponsible} />
        </div>
        <fieldset className="space-y-2">
          <legend className="text-sm font-medium">{t('bills.installment.title')}</legend>
          <div className="grid grid-cols-2 gap-4">
            <div className="space-y-2">
              <Label htmlFor="bill-detail-installment-number">{t('bills.installment.number')}</Label>
              <Input
                id="bill-detail-installment-number"
                inputMode="numeric"
                autoComplete="off"
                maxLength={4}
                value={numberText}
                aria-invalid={!installment || undefined}
                aria-describedby="bill-detail-installment-note"
                onChange={(e) => setNumberText(e.target.value)}
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="bill-detail-installment-total">{t('bills.installment.total')}</Label>
              <Input
                id="bill-detail-installment-total"
                inputMode="numeric"
                autoComplete="off"
                maxLength={4}
                value={totalText}
                aria-invalid={!installment || undefined}
                aria-describedby="bill-detail-installment-note"
                onChange={(e) => setTotalText(e.target.value)}
              />
            </div>
          </div>
          <p id="bill-detail-installment-note" aria-live="polite" className="min-h-4 text-xs text-muted-foreground">
            {installment
              ? t('bills.installment.hint')
              : <span className={ERROR_TEXT}>{t('bills.installment.invalid')}</span>}
          </p>
        </fieldset>
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onClose}>{t('common.cancel')}</Button>
          <Button type="submit" disabled={!installment || mutation.isPending}>
            {mutation.isPending ? t('common.loading') : t('common.save')}
          </Button>
        </DialogFooter>
      </form>
    </>
  )
}

// --- Marking one paid by hand -------------------------------------------------

export function BillPayDialog({ bill, onClose }: { bill: Bill | null; onClose: () => void }) {
  return (
    <Dialog open={!!bill} onOpenChange={(open) => !open && onClose()}>
      <DialogContent className={DIALOG}>
        {bill && (
          <WhenLocaleSettled>
            <PayForm key={bill.key} bill={bill} onClose={onClose} />
          </WhenLocaleSettled>
        )}
      </DialogContent>
    </Dialog>
  )
}

function PayForm({ bill, onClose }: { bill: Bill; onClose: () => void }) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const refresh = useRefresh()
  const [amountText, setAmountText] = useState(formatAmountInput(Number(bill.remaining), locale, 2, 2))
  const [paidOn, setPaidOn] = useState(localDateString())
  const amount = readAmount(amountText, locale, MONEY)
  const invalid = amount == null
  const unreadable = unreadableAmount(amountText, locale, MONEY)
  const mutation = useMutation({
    mutationFn: () => billsApi.pay({
      paid_on: paidOn,
      allocations: [{ target: targetOf(bill), amount: (amount ?? 0).toFixed(2) }],
    }),
    onSuccess: async () => {
      await refresh()
      toast.success(t('bills.pay.saved', moneyContext(bill.direction)))
      onClose()
    },
    onError: (error) => toast.error(billError(error, t)),
  })
  return (
    <>
      <DialogHeader>
        <DialogTitle>{t('bills.pay.title', moneyContext(bill.direction))}</DialogTitle>
        <DialogDescription>{t('bills.pay.hint')}</DialogDescription>
      </DialogHeader>
      <form className="min-w-0 space-y-4" onSubmit={(event) => { event.preventDefault(); if (!invalid) mutation.mutate() }}>
        <p className="text-sm font-medium">{bill.description}</p>
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-2">
            <Label htmlFor="bill-pay-amount">{t('bills.pay.amount', moneyContext(bill.direction))}</Label>
            <Input
              id="bill-pay-amount"
              inputMode="decimal"
              autoComplete="off"
              value={amountText}
              aria-invalid={unreadable || undefined}
              aria-describedby="bill-pay-note"
              onChange={(e) => setAmountText(e.target.value)}
            />
          </div>
          <div className="space-y-2">
            <Label id="bill-pay-date-label" htmlFor="bill-pay-date">{t('bills.pay.date', moneyContext(bill.direction))}</Label>
            <DatePickerInput id="bill-pay-date" labelledBy="bill-pay-date-label" value={paidOn} onChange={setPaidOn} className="w-full" />
          </div>
        </div>
        <p id="bill-pay-note" aria-live="polite" className="min-h-4 text-xs text-muted-foreground">
          {unreadable
            ? <span className={ERROR_TEXT}>{t('common.invalidAmount', { example: formatAmountInput(1234.5, locale, 2, 2) })}</span>
            : t('bills.pay.owed', { amount: formatCurrency(Number(bill.remaining), bill.currency, locale) })}
        </p>
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onClose}>{t('common.cancel')}</Button>
          <Button type="submit" disabled={invalid || mutation.isPending}>
            {mutation.isPending ? t('common.loading') : t('bills.pay.submit', moneyContext(bill.direction))}
          </Button>
        </DialogFooter>
      </form>
    </>
  )
}

// --- Paying several with one transaction --------------------------------------

export function BillLinkDialog({ bill, bills, onClose }: { bill: Bill | null; bills: Bill[]; onClose: () => void }) {
  return (
    <Dialog open={!!bill} onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-lg">
        {bill && (
          <WhenLocaleSettled>
            <LinkForm key={bill.key} bill={bill} bills={bills} onClose={onClose} />
          </WhenLocaleSettled>
        )}
      </DialogContent>
    </Dialog>
  )
}

function LinkForm({ bill, bills, onClose }: { bill: Bill; bills: Bill[]; onClose: () => void }) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const dateLocale = useDateLocale()
  const refresh = useRefresh()
  const [search, setSearch] = useState('')
  const [chosen, setChosen] = useState<BillCandidate | null>(null)
  const [picked, setPicked] = useState<string[]>([bill.key])
  const [amounts, setAmounts] = useState<Record<string, string>>({})

  const { data: candidates, isLoading } = useQuery({
    queryKey: ['bills', 'candidates', bill.direction, bill.due_date, search],
    queryFn: () => billsApi.candidates(bill.direction, bill.due_date, search),
  })
  const together = useMemo(() => payableTogether(bills, bill.direction, bill.currency), [bills, bill])
  const money = (value: number | string, currency = bill.currency) => formatCurrency(Number(value), currency, locale)
  const day = (iso: string) => new Date(`${iso}T12:00:00`).toLocaleDateString(dateLocale)

  const choose = (candidate: BillCandidate) => {
    setChosen(candidate)
    const shares = shareOut(Number(candidate.free), together.filter((b) => picked.includes(b.key)))
    setAmounts(Object.fromEntries(Object.entries(shares).map(([key, value]) => [key, formatAmountInput(value, locale, 2, 2)])))
  }
  const toggle = (other: Bill, on: boolean) => {
    const next = on ? [...picked, other.key] : picked.filter((key) => key !== other.key)
    setPicked(next)
    if (chosen) {
      const used = next.filter((key) => key !== other.key).reduce((sum, key) => sum + (readAmount(amounts[key] ?? '', locale, MONEY) ?? 0), 0)
      const share = on ? Math.max(0, Math.min(Number(other.remaining), Number(chosen.free) - used)) : 0
      setAmounts({ ...amounts, [other.key]: on ? formatAmountInput(share, locale, 2, 2) : '' })
    }
  }

  const parsed = picked.map((key) => readAmount(amounts[key] ?? '', locale, MONEY))
  const used = parsed.reduce<number>((sum, value) => sum + (value ?? 0), 0)
  const over = chosen != null && Math.round(used * 100) > Math.round(Number(chosen.free) * 100)
  const sameCurrency = chosen == null || chosen.currency === bill.currency
  const ready = chosen != null && sameCurrency && !over && picked.length > 0
    && parsed.every((value) => value != null)

  const mutation = useMutation({
    mutationFn: () => billsApi.pay({
      transaction_id: chosen?.id,
      allocations: picked.map((key) => {
        const target = together.find((b) => b.key === key) ?? bill
        const value = readAmount(amounts[key] ?? '', locale, MONEY) ?? 0
        return { target: targetOf(target), amount: value.toFixed(2) }
      }),
    }),
    onSuccess: async () => {
      await refresh()
      toast.success(t('bills.link.saved'))
      onClose()
    },
    onError: (error) => toast.error(billError(error, t)),
  })

  return (
    <>
      <DialogHeader>
        <DialogTitle>{t('bills.link.title')}</DialogTitle>
        <DialogDescription>{t('bills.link.hint', moneyContext(bill.direction))}</DialogDescription>
      </DialogHeader>
      <form className="min-w-0 space-y-4" onSubmit={(event) => { event.preventDefault(); if (ready) mutation.mutate() }}>
        <div className="space-y-2">
          <Label htmlFor="bill-link-search">{t('bills.link.search')}</Label>
          <Input id="bill-link-search" value={search} maxLength={100} onChange={(e) => setSearch(e.target.value)} />
        </div>
        <fieldset className="space-y-1">
          <legend className="sr-only">{t('bills.link.transactions')}</legend>
          {isLoading && <p className="text-sm text-muted-foreground">{t('common.loading')}</p>}
          {!isLoading && !candidates?.length && <p className="text-sm text-muted-foreground">{t('bills.link.none')}</p>}
          <div className="max-h-56 space-y-1 overflow-y-auto">
            {candidates?.map((candidate) => (
              <label
                key={candidate.id}
                className="flex cursor-pointer items-center gap-3 rounded-md border border-transparent px-2 py-1.5 text-sm hover:bg-accent has-[:checked]:border-primary has-[:checked]:bg-accent/60"
              >
                <input
                  type="radio"
                  name="bill-link-transaction"
                  className="accent-primary"
                  checked={chosen?.id === candidate.id}
                  onChange={() => choose(candidate)}
                />
                <span className="min-w-0 flex-1">
                  <span className="block truncate">{candidate.description}</span>
                  <span className="block text-xs text-muted-foreground">
                    {day(candidate.date)}
                    {candidate.free !== candidate.amount && ` · ${t('bills.link.free', { amount: money(candidate.free, candidate.currency) })}`}
                  </span>
                </span>
                <span className="whitespace-nowrap tabular-nums">{money(candidate.amount, candidate.currency)}</span>
              </label>
            ))}
          </div>
        </fieldset>
        {chosen && (
          <fieldset className="space-y-2">
            <legend className="text-sm font-medium">{t('bills.link.bills', moneyContext(bill.direction))}</legend>
            {together.map((other) => {
              const on = picked.includes(other.key)
              return (
                <div key={other.key} className="flex items-center gap-3 text-sm">
                  <input
                    id={`bill-link-${other.key}`}
                    type="checkbox"
                    className="accent-primary"
                    checked={on}
                    onChange={(e) => toggle(other, e.target.checked)}
                  />
                  <label htmlFor={`bill-link-${other.key}`} className="min-w-0 flex-1">
                    <span className="block truncate">{other.description}</span>
                    <span className="block text-xs text-muted-foreground">
                      {day(other.due_date)} · {t('bills.link.owed', { amount: money(other.remaining) })}
                    </span>
                  </label>
                  <Input
                    aria-label={t('bills.link.share', { name: other.description })}
                    className="w-28"
                    inputMode="decimal"
                    disabled={!on}
                    aria-invalid={(on && unreadableAmount(amounts[other.key] ?? '', locale, MONEY)) || undefined}
                    value={amounts[other.key] ?? ''}
                    onChange={(e) => setAmounts({ ...amounts, [other.key]: e.target.value })}
                  />
                </div>
              )
            })}
            <p aria-live="polite" className={`text-xs ${over || !sameCurrency ? ERROR_TEXT : 'text-muted-foreground'}`}>
              {!sameCurrency
                ? t('bills.errors.bill_currency_mismatch')
                : over
                  ? t('bills.link.over', { used: money(used), free: money(chosen.free) })
                  : t('bills.link.total', { used: money(used), free: money(chosen.free) })}
            </p>
          </fieldset>
        )}
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onClose}>{t('common.cancel')}</Button>
          <Button type="submit" disabled={!ready || mutation.isPending}>
            {mutation.isPending ? t('common.loading') : t('bills.link.submit')}
          </Button>
        </DialogFooter>
      </form>
    </>
  )
}
