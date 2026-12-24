// Choosing by hand the transaction of a queued receipt, or creating it (ADR F0039).
import { useDeferredValue, useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link2, Loader2, Plus } from 'lucide-react'
import { toast } from 'sonner'

import { CategorySelect } from '@/components/category-select'
import { Button } from '@/components/ui/button'
import { DatePickerInput } from '@/components/ui/date-picker-input'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { WhenLocaleSettled } from '@/components/when-locale-settled'
import { useDateLocale, useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { getAccountName, sortAccountsByDisplayName } from '@/lib/account-utils'
import { readAmount, unreadableAmount } from '@/lib/amount-bounds'
import { accounts as accountsApi, categories as categoriesApi, categoryGroups as categoryGroupsApi } from '@/lib/api'
import { localDateString } from '@/lib/date-utils'
import { formatAmountInput, formatCurrency } from '@/lib/format'
import { RECEIPT_QUEUE_KEY, receiptError, receiptQueueApi, type QueuedReceipt, type ReceiptCandidate } from '@/lib/receipt-queue'

export function CandidateList({ candidates, busy, onPick }: {
  candidates: ReceiptCandidate[]
  busy: boolean
  onPick: (transactionId: string) => void
}) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const dateLocale = useDateLocale()
  const { mask } = usePrivacyMode()
  return (
    <ul className="divide-y rounded-lg border">
      {candidates.map((found) => (
        <li key={found.transaction_id} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2">
          <div className="min-w-0 flex-1 basis-40">
            <p className="text-sm break-words">{found.description}</p>
            <p className="text-xs text-muted-foreground">
              {new Date(`${found.date}T12:00:00`).toLocaleDateString(dateLocale)} · {found.account_name}
              {found.attachments > 0 && ` · ${t('documentAi.receipt.hasAttachments', { count: found.attachments })}`}
            </p>
          </div>
          <span className="text-sm tabular-nums">
            {found.installments && `${found.installments} × `}{mask(formatCurrency(Number(found.amount), found.currency, locale))}
          </span>
          <Button
            variant="outline" className="h-11 sm:h-8" disabled={busy}
            aria-label={`${t('receipts.link')}: ${found.description}`}
            onClick={() => onPick(found.transaction_id)}
          >
            <Link2 />{t('receipts.link')}
          </Button>
        </li>
      ))}
    </ul>
  )
}

function PickTransaction({ receipt, busy, onPick }: {
  receipt: QueuedReceipt
  busy: boolean
  onPick: (transactionId: string) => void
}) {
  const { t } = useTranslation()
  const [text, setText] = useState('')
  const search = useDeferredValue(text.trim())
  const { data: found, isError } = useQuery({
    queryKey: [RECEIPT_QUEUE_KEY, receipt.id, 'candidates', search],
    queryFn: () => receiptQueueApi.candidates(receipt.id, search),
    placeholderData: (before) => before,
  })
  return (
    <div className="space-y-3">
      <div className="space-y-2">
        <Label htmlFor="receipt-search">{t('receipts.search')}</Label>
        <Input id="receipt-search" value={text} maxLength={100} onChange={(event) => setText(event.target.value)} />
        <p className="text-xs text-muted-foreground">{t('receipts.searchHint')}</p>
      </div>
      {isError ? (
        <p role="alert" className="text-sm text-muted-foreground">{t('common.error')}</p>
      ) : !found ? (
        <Loader2 className="mx-auto animate-spin text-muted-foreground" aria-label={t('common.loading')} />
      ) : found.length ? (
        <CandidateList candidates={found} busy={busy} onPick={onPick} />
      ) : (
        <p className="text-sm text-muted-foreground">{t(search ? 'common.noResults' : 'receipts.noCandidates')}</p>
      )}
    </div>
  )
}

function CreateTransaction({ receipt, onDone, onBack }: { receipt: QueuedReceipt; onDone: () => void; onBack: () => void }) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const [description, setDescription] = useState(receipt.merchant ?? '')
  const [amountText, setAmountText] = useState(receipt.total ? formatAmountInput(Number(receipt.total), locale, 2, 2) : '')
  const [date, setDate] = useState(receipt.purchased_on ?? localDateString())
  // None up front: the first in the list may be a loan.
  const [accountId, setAccountId] = useState('')
  const [categoryId, setCategoryId] = useState('')
  const { data: accountsList = [] } = useQuery({ queryKey: ['accounts'], queryFn: () => accountsApi.list() })
  const { data: categoriesList = [] } = useQuery({ queryKey: ['categories'], queryFn: categoriesApi.list })
  const { data: groupsList = [] } = useQuery({ queryKey: ['category-groups'], queryFn: categoryGroupsApi.list })
  const open = sortAccountsByDisplayName(accountsList.filter((account) => !account.is_closed))
  const bounds = { places: 2, min: 0.01 }
  const amount = readAmount(amountText, locale, bounds)
  const amountInvalid = unreadableAmount(amountText, locale, bounds)

  const create = useMutation({
    mutationFn: () => receiptQueueApi.createTransaction(receipt.id, {
      account_id: accountId,
      description: description.trim(),
      amount: (amount as number).toFixed(2),
      date,
      type: receipt.kind === 'refund' ? 'credit' : 'debit',
      currency: receipt.currency,
      category_id: categoryId || null,
    }),
    onSuccess: () => {
      toast.success(t('documentAi.receipt.created'))
      onDone()
    },
    onError: (error) => toast.error(receiptError(t, error)),
  })
  const ready = !!accountId && !!description.trim() && amount !== null && !amountInvalid && !!date

  return (
    <form
      className="space-y-4"
      onSubmit={(event) => {
        event.preventDefault()
        if (ready && !create.isPending) create.mutate()
      }}
    >
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="space-y-2 sm:col-span-2">
          <Label htmlFor="receipt-new-description">{t('transactions.description')}</Label>
          <Input id="receipt-new-description" value={description} maxLength={500} onChange={(event) => setDescription(event.target.value)} />
        </div>
        <div className="space-y-2">
          <Label htmlFor="receipt-new-amount">{t('transactions.amount')}</Label>
          <Input
            id="receipt-new-amount" inputMode="decimal" value={amountText} aria-invalid={amountInvalid}
            aria-describedby={amountInvalid ? 'receipt-new-amount-error' : undefined}
            onChange={(event) => setAmountText(event.target.value)}
          />
          {amountInvalid && (
            <p id="receipt-new-amount-error" className="text-xs text-destructive">
              {t('common.invalidAmount', { example: formatAmountInput(1234.5, locale, 2, 2) })}
            </p>
          )}
        </div>
        <div className="space-y-2">
          <Label id="receipt-new-date-label" htmlFor="receipt-new-date">{t('transactions.date')}</Label>
          <DatePickerInput id="receipt-new-date" labelledBy="receipt-new-date-label" className="w-full" value={date} onChange={setDate} />
        </div>
        <div className="space-y-2">
          <Label htmlFor="receipt-new-account">{t('transactions.account')}</Label>
          <Select value={accountId} onValueChange={setAccountId}>
            <SelectTrigger id="receipt-new-account" className="w-full"><SelectValue placeholder={t('import.selectAccount')} /></SelectTrigger>
            <SelectContent>
              {open.map((account) => <SelectItem key={account.id} value={account.id}>{getAccountName(account)}</SelectItem>)}
            </SelectContent>
          </Select>
        </div>
        <div className="space-y-2">
          <Label id="receipt-new-category-label">{t('transactions.category')}</Label>
          <CategorySelect
            value={categoryId} onChange={setCategoryId} categories={categoriesList} groups={groupsList}
            allowNone labelledBy="receipt-new-category-label"
          />
        </div>
      </div>
      <DialogFooter>
        <Button type="button" variant="outline" className="h-11 sm:h-9" disabled={create.isPending} onClick={onBack}>{t('common.back')}</Button>
        <Button type="submit" className="h-11 sm:h-9" disabled={!ready || create.isPending}>
          {create.isPending && <Loader2 className="animate-spin" />}
          {t('documentAi.receipt.create')}
        </Button>
      </DialogFooter>
    </form>
  )
}

export function ReceiptResolveDialog({ receipt, busy, onPick, onDone, onClose }: {
  receipt: QueuedReceipt | null
  busy: boolean
  onPick: (transactionId: string) => void
  /** The transaction was created and linked. */
  onDone: () => void
  onClose: () => void
}) {
  const { t } = useTranslation()
  const [creating, setCreating] = useState(false)
  const close = () => {
    setCreating(false)
    onClose()
  }
  return (
    <Dialog open={!!receipt} onOpenChange={(open) => !open && close()}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] grid-cols-[minmax(0,1fr)] overflow-y-auto sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{t(creating ? 'documentAi.receipt.create' : 'receipts.chooseTransaction')}</DialogTitle>
          <DialogDescription>{receipt?.merchant ?? t('receipts.unnamed')}</DialogDescription>
        </DialogHeader>
        {receipt && (creating ? (
          <WhenLocaleSettled>
            <CreateTransaction
              key={receipt.id} receipt={receipt} onBack={() => setCreating(false)}
              onDone={() => { setCreating(false); onDone() }}
            />
          </WhenLocaleSettled>
        ) : (
          <>
            <PickTransaction key={receipt.id} receipt={receipt} busy={busy} onPick={onPick} />
            <DialogFooter>
              <Button variant="outline" className="h-11 sm:h-9" disabled={busy} onClick={() => setCreating(true)}>
                <Plus />{t('documentAi.receipt.create')}
              </Button>
            </DialogFooter>
          </>
        ))}
      </DialogContent>
    </Dialog>
  )
}
