// The items of a purchase (ADR F0035), in a screen of their own: the photos
// of the receipt, what was read from them, and whether it adds up.
import { useId, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { AlertTriangle, Check, Pencil, Plus, ShoppingBasket, Trash2 } from 'lucide-react'
import { toast } from 'sonner'

import { PurchaseReceiptPhotos } from '@/components/purchase-receipt-photos'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Skeleton } from '@/components/ui/skeleton'
import { Hint } from '@/components/ui/tooltip'
import { useWorkspace } from '@/contexts/workspace-context'
import { useAmountNotation, type AmountNotation } from '@/hooks/use-amount-reader'
import { useDateLocale, useDisplayLocale } from '@/hooks/use-display-locale'
import { useDocumentAiStatus } from '@/hooks/use-document-extraction'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { usePurchaseItems } from '@/hooks/use-purchase-items'
import { formatAmountInput, formatCurrency, formatUnits } from '@/lib/format'
import {
  checkOf, contentOf, draftOf, emptyItem, formatUnitPrice, isReading, itemErrors, PURCHASE_ITEMS_KEY, purchaseItemsApi,
  purchaseItemsError, readErrorMessage, totalErrors, withAmount,
  type Draft, type DraftItem, type ItemField, type PurchaseItems, type PurchaseItemsContent, type TotalField,
} from '@/lib/purchase-items'
import type { Transaction } from '@/types'

const GOOD = 'text-emerald-700 dark:text-emerald-400'
const WARN = 'text-amber-700 dark:text-amber-400'
const ROW =
  'flex min-h-11 w-full items-center gap-3 rounded-md px-2 py-2 text-start transition-colors enabled:hover:bg-accent ' +
  'enabled:hover:text-accent-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/50'

/** Says a line opens for editing; gone when it does not. */
function EditMark({ disabled }: { disabled: boolean }) {
  return disabled ? null : <Pencil size={14} className="shrink-0 text-muted-foreground" aria-hidden="true" data-testid="edit-mark" />
}

export function PurchaseItemsDialog({ transaction, onClose }: {
  transaction: Transaction | null
  onClose: () => void
}) {
  // An edit not saved yet: closing asks first.
  const [dirty, setDirty] = useState(false)
  const [leaving, setLeaving] = useState(false)
  const close = () => {
    setDirty(false)
    setLeaving(false)
    onClose()
  }
  const leave = () => {
    if (dirty) setLeaving(true)
    else close()
  }
  return (
    <Dialog open={!!transaction} onOpenChange={(open) => { if (!open) leave() }}>
      <DialogContent
        // Opened from the transaction's own dialog, a drop or a paste here
        // would reach that form too: React events follow the component tree.
        onDrop={(event) => event.stopPropagation()}
        onPaste={(event) => event.stopPropagation()}
        className="flex h-dvh max-h-dvh max-w-none flex-col gap-0 rounded-none p-0 sm:h-auto sm:max-h-[calc(100dvh-2rem)] sm:max-w-3xl sm:rounded-lg"
      >
        {transaction && (
          <Loaded
            key={transaction.id}
            transaction={transaction}
            leaving={leaving}
            onStay={() => setLeaving(false)}
            onDirty={setDirty}
            onClose={close}
          />
        )}
      </DialogContent>
    </Dialog>
  )
}

interface ScreenProps {
  transaction: Transaction
  leaving: boolean
  onStay: () => void
  onDirty: (dirty: boolean) => void
  onClose: () => void
}

function Loaded(props: ScreenProps) {
  const { t } = useTranslation()
  const { transaction } = props
  const locale = useDisplayLocale()
  const dateLocale = useDateLocale()
  const { mask } = usePrivacyMode()
  const { data, isError, refetch } = usePurchaseItems(transaction.id)
  const about = [
    transaction.payee_name || transaction.payee || transaction.description,
    new Date(`${transaction.date}T00:00:00`).toLocaleDateString(dateLocale),
    mask(formatCurrency(Math.abs(Number(transaction.amount)), transaction.currency, locale)),
  ].join(' · ')
  return (
    <>
      <DialogHeader className="border-b px-4 py-4 text-start sm:px-6">
        <DialogTitle className="pe-8">{t('purchaseItems.title')}</DialogTitle>
        <DialogDescription className="pe-8">{about}</DialogDescription>
      </DialogHeader>
      {data ? <Screen {...props} data={data} /> : isError ? (
        <div className="space-y-3 p-6 text-sm" role="alert">
          <p>{t('common.error')}</p>
          <Button type="button" variant="outline" onClick={() => refetch()}>{t('documentAi.retry')}</Button>
        </div>
      ) : (
        <div className="space-y-2 p-6" aria-busy="true"><Skeleton className="h-24" /><Skeleton className="h-11" /><Skeleton className="h-11" /></div>
      )}
    </>
  )
}

const EMPTY = (currency: string): PurchaseItemsContent => ({ items: [], currency, total: null, discount: '0', extra: '0' })

function Screen({ transaction, data, leaving, onStay, onDirty, onClose }: ScreenProps & { data: PurchaseItems }) {
  const { t } = useTranslation()
  const { canWrite } = useWorkspace()
  const { enabled: canRead } = useDocumentAiStatus()
  const queryClient = useQueryClient()
  const notation = useAmountNotation()
  // What the person changed; null shows what the server has.
  const [edited, setEdited] = useState<Draft | null>(null)
  const [open, setOpen] = useState<string | null>(null)

  const reading = isReading(data)
  const source = data.proposal ?? data.saved ?? EMPTY(transaction.currency)
  // By content, not identity: lines keep their keys, and an open one stays
  // open, while the server answers the same.
  const version = JSON.stringify(source)
  const [seed, setSeed] = useState(() => ({ version, draft: draftOf(source, notation.locale) }))
  if (seed.version !== version) setSeed({ version, draft: draftOf(source, notation.locale) })
  const draft = edited ?? seed.draft
  const content = contentOf(draft, notation.read)

  const change = (next: Draft | null) => {
    setEdited(next)
    onDirty(next !== null)
  }
  const store = (next: PurchaseItems) => {
    queryClient.setQueryData([PURCHASE_ITEMS_KEY, transaction.id], next)
    change(null)
    setOpen(null)
  }

  const save = useMutation({
    mutationFn: (next: PurchaseItemsContent) => purchaseItemsApi.save(transaction.id, next),
    onSuccess: (next) => {
      store(next)
      toast.success(t('purchaseItems.saved'))
      queryClient.invalidateQueries({ queryKey: [PURCHASE_ITEMS_KEY], exact: true })
      // A search by item finds it from now on.
      queryClient.invalidateQueries({ queryKey: ['transactions'] })
      onClose()
    },
    onError: (error) => toast.error(purchaseItemsError(t, error)),
  })
  const read = useMutation({
    mutationFn: (ids: string[]) => purchaseItemsApi.read(transaction.id, ids),
    onSuccess: store,
    onError: (error) => toast.error(purchaseItemsError(t, error)),
  })
  const discard = useMutation({
    mutationFn: () => purchaseItemsApi.discardRead(transaction.id),
    onSuccess: async () => {
      change(null)
      setOpen(null)
      await queryClient.invalidateQueries({ queryKey: [PURCHASE_ITEMS_KEY, transaction.id] })
    },
    onError: (error) => toast.error(purchaseItemsError(t, error)),
  })

  const locked = !canWrite || reading || read.isPending || save.isPending
  const setItem = (item: DraftItem) =>
    change({ ...draft, items: draft.items.map((old) => (old.key === item.key ? item : old)) })
  const addItem = () => {
    const item = emptyItem()
    change({ ...draft, items: [...draft.items, item] })
    setOpen(item.key)
  }

  return (
    <>
      <div className="min-h-0 flex-1 space-y-5 overflow-y-auto px-4 py-4 sm:px-6">
        {canRead && (
          <PurchaseReceiptPhotos
            transactionId={transaction.id}
            lastRead={data.read?.attachment_ids ?? null}
            reading={reading}
            starting={read.isPending}
            canWrite={canWrite}
            onRead={(ids) => read.mutate(ids)}
          />
        )}
        <div role="status" className="space-y-2 empty:hidden">
          {reading && <p className="text-sm text-muted-foreground">{t('purchaseItems.readingHint')}</p>}
          {data.read?.status === 'failed' && (
            <p className="flex gap-2 text-sm text-destructive">
              <AlertTriangle size={16} className="mt-0.5 shrink-0" aria-hidden="true" />
              {readErrorMessage(t, data.read.error_code)}
            </p>
          )}
          {data.proposal && (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border bg-muted/50 px-3 py-2 text-sm">
              <span className="min-w-0 flex-1 basis-60">{t(data.read ? 'purchaseItems.proposal' : 'purchaseItems.proposalFromReceipt')}</span>
              {data.read && canWrite && (
                <Button type="button" variant="outline" className="h-11 sm:h-8" disabled={discard.isPending} onClick={() => discard.mutate()}>
                  {t('purchaseItems.discard')}
                </Button>
              )}
            </div>
          )}
        </div>

        <section aria-label={t('purchaseItems.items')} className="space-y-1">
          <h3 className="text-sm font-medium">
            {t('purchaseItems.items')}{draft.items.length > 0 && ` (${draft.items.length})`}
          </h3>
          {draft.items.length === 0 && !reading && (
            <p className="py-4 text-sm text-muted-foreground">{t(canRead ? 'purchaseItems.empty' : 'purchaseItems.emptyByHand')}</p>
          )}
          <ul className="-mx-2 divide-y">
            {draft.items.map((item) => (
              <li key={item.key} className="py-0.5">
                {open === item.key && !locked ? (
                  <ItemFields
                    item={item}
                    notation={notation}
                    onChange={setItem}
                    onDone={() => setOpen(null)}
                    onRemove={() => {
                      setOpen(null)
                      change({ ...draft, items: draft.items.filter((old) => old.key !== item.key) })
                    }}
                  />
                ) : (
                  <ItemRow item={item} currency={draft.currency} notation={notation} disabled={locked} onOpen={() => setOpen(item.key)} />
                )}
              </li>
            ))}
          </ul>
          {canWrite && (
            <Button type="button" variant="outline" className="h-11 sm:h-9" disabled={locked} onClick={addItem}>
              <Plus />{t('purchaseItems.addItem')}
            </Button>
          )}
        </section>

        {(draft.items.length > 0 || draft.total) && (
          <Totals draft={draft} notation={notation} disabled={locked} onChange={change} />
        )}
      </div>

      <div className="space-y-3 border-t px-4 pt-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] sm:px-6">
        {draft.items.length > 0 && <CheckLine draft={draft} notation={notation} />}
        {leaving ? (
          <div role="alertdialog" aria-label={t('purchaseItems.unsaved')} className="flex flex-wrap items-center justify-end gap-2">
            <span className="me-auto text-sm">{t('purchaseItems.unsaved')}</span>
            <Button type="button" variant="outline" className="h-11 sm:h-9" onClick={onClose}>{t('purchaseItems.leave')}</Button>
            <Button type="button" autoFocus className="h-11 sm:h-9" onClick={onStay}>{t('purchaseItems.keepEditing')}</Button>
          </div>
        ) : (
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" className="h-11 sm:h-9" onClick={onClose}>
              {t(edited || data.proposal ? 'common.cancel' : 'common.close')}
            </Button>
            {canWrite && (
              <Button
                type="button"
                className="h-11 sm:h-9"
                disabled={locked || !content || (!edited && !data.proposal)}
                onClick={() => content && save.mutate(content)}
              >
                {save.isPending ? t('common.loading') : t('common.save')}
              </Button>
            )}
          </div>
        )}
      </div>
    </>
  )
}

function ItemRow({ item, currency, notation, disabled, onOpen }: {
  item: DraftItem
  currency: string
  notation: AmountNotation
  disabled: boolean
  onOpen: () => void
}) {
  const { t } = useTranslation()
  const { mask } = usePrivacyMode()
  const quantity = notation.read(item.quantity)
  const unitPrice = notation.read(item.unitPrice)
  const amount = notation.read(item.amount)
  const wrong = itemErrors(item, notation.read).length > 0
  // One unit at the line's own price says nothing the line does not.
  const each = quantity === 1 && unitPrice === amount ? '' : [
    quantity !== null ? `${formatUnits(quantity, notation.locale)}${item.unit ? ` ${item.unit}` : ''}` : '',
    unitPrice !== null ? mask(formatUnitPrice(unitPrice, currency, notation.locale)) : '',
  ].filter(Boolean).join(' × ')
  return (
    <button type="button" disabled={disabled} onClick={onOpen} className={ROW}>
      <span className="min-w-0 flex-1">
        <span className="flex items-baseline justify-between gap-3">
          <span className="min-w-0 text-sm break-words">{item.description || t('purchaseItems.noDescription')}</span>
          <span className={`shrink-0 text-sm tabular-nums ${amount === null ? 'text-muted-foreground' : 'font-medium'}`}>
            {amount === null ? t('purchaseItems.noPrice') : mask(formatCurrency(amount, currency, notation.locale))}
          </span>
      </span>
      {each && <span className="block text-xs text-muted-foreground tabular-nums">{each}</span>}
      {wrong && <span className="block text-xs text-destructive">{t('purchaseItems.fixLine')}</span>}
      </span>
      <EditMark disabled={disabled} />
    </button>
  )
}

function ItemFields({ item, notation, onChange, onDone, onRemove }: {
  item: DraftItem
  notation: AmountNotation
  onChange: (item: DraftItem) => void
  onDone: () => void
  onRemove: () => void
}) {
  const { t } = useTranslation()
  const id = useId()
  const wrong = itemErrors(item, notation.read)
  const field = (name: ItemField | 'unit', label: string, className: string, limit: number, set: (value: string) => DraftItem) => (
    <div className={`space-y-1 ${className}`}>
      <Label htmlFor={`${id}-${name}`} className="text-xs">{label}</Label>
      <Input
        id={`${id}-${name}`}
        className="h-11 sm:h-9"
        value={item[name]}
        maxLength={limit}
        autoComplete="off"
        autoFocus={name === 'description'}
        inputMode={name === 'description' || name === 'unit' ? undefined : 'decimal'}
        aria-invalid={(name !== 'unit' && wrong.includes(name)) || undefined}
        onChange={(event) => onChange(set(event.target.value))}
        onKeyDown={(event) => { if (event.key === 'Enter') { event.preventDefault(); onDone() } }}
      />
    </div>
  )
  return (
    <div className="space-y-3 rounded-md border bg-card p-3">
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        {field('description', t('purchaseItems.description'), 'col-span-2 sm:col-span-4', 200, (description) => ({ ...item, description }))}
        {field('quantity', t('purchaseItems.quantity'), '', 20, (quantity) => withAmount({ ...item, quantity }, notation.read, notation.locale))}
        {field('unit', t('purchaseItems.unit'), '', 12, (unit) => ({ ...item, unit: unit.toUpperCase() }))}
        {field('unitPrice', t('purchaseItems.unitPrice'), '', 20, (unitPrice) => withAmount({ ...item, unitPrice }, notation.read, notation.locale))}
        {field('amount', t('purchaseItems.amount'), '', 20, (amount) => ({ ...item, amount }))}
      </div>
      <p aria-live="polite" className="text-xs text-destructive empty:hidden">
        {wrong.includes('description')
          ? t('purchaseItems.needsDescription')
          : wrong.length > 0 && t('common.invalidAmount', { example: formatAmountInput(1234.5, notation.locale, 2, 2) })}
      </p>
      <div className="flex justify-between gap-2">
        <Button type="button" variant="ghost" className="h-11 text-destructive hover:text-destructive sm:h-9" onClick={onRemove}>
          <Trash2 />{t('purchaseItems.removeItem')}
        </Button>
        <Button type="button" variant="outline" className="h-11 sm:h-9" onClick={onDone}>{t('purchaseItems.done')}</Button>
      </div>
    </div>
  )
}

function Totals({ draft, notation, disabled, onChange }: {
  draft: Draft
  notation: AmountNotation
  disabled: boolean
  onChange: (draft: Draft) => void
}) {
  const { t } = useTranslation()
  const { mask } = usePrivacyMode()
  const id = useId()
  const [open, setOpen] = useState(false)
  const wrong = totalErrors(draft, notation.read)
  const labels: Record<TotalField, string> = {
    total: t('purchaseItems.total'), discount: t('purchaseItems.discountField'), extra: t('purchaseItems.extra'),
  }
  if (open && !disabled) {
    return (
      <div className="space-y-3 rounded-md border bg-card p-3">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          {(['total', 'discount', 'extra'] as const).map((name) => (
            <div key={name} className="space-y-1">
              <Label htmlFor={`${id}-${name}`} className="text-xs">{labels[name]}</Label>
              <Input
                id={`${id}-${name}`}
                className="h-11 sm:h-9"
                inputMode="decimal"
                autoComplete="off"
                maxLength={20}
                value={draft[name]}
                aria-invalid={wrong.includes(name) || undefined}
                onChange={(event) => onChange({ ...draft, [name]: event.target.value })}
              />
            </div>
          ))}
        </div>
        <p aria-live="polite" className="text-xs text-destructive empty:hidden">
          {wrong.length > 0 && t('common.invalidAmount', { example: formatAmountInput(1234.5, notation.locale, 2, 2) })}
        </p>
        <div className="flex justify-end">
          <Button type="button" variant="outline" className="h-11 sm:h-9" onClick={() => setOpen(false)}>{t('purchaseItems.done')}</Button>
        </div>
      </div>
    )
  }
  const shown = (['discount', 'extra', 'total'] as const).filter((name) => name === 'total' || draft[name].trim())
  return (
    <div className="-mx-2">
      <button type="button" disabled={disabled} onClick={() => setOpen(true)} className={ROW}>
        <span className="min-w-0 flex-1">
          {shown.map((name) => {
            const value = notation.read(draft[name])
            return (
              <span key={name} className="flex justify-between gap-3 text-sm">
                <span className={name === 'total' ? 'font-medium' : 'text-muted-foreground'}>{labels[name]}</span>
                <span className={`tabular-nums ${name === 'total' && value !== null ? 'font-medium' : 'text-muted-foreground'}`}>
                  {value === null
                    ? t('purchaseItems.notInformed')
                    : mask(formatCurrency(name === 'discount' ? -value : value, draft.currency, notation.locale))}
                </span>
              </span>
            )
          })}
        </span>
        <EditMark disabled={disabled} />
      </button>
    </div>
  )
}

function CheckLine({ draft, notation }: { draft: Draft; notation: AmountNotation }) {
  const { t } = useTranslation()
  const { mask } = usePrivacyMode()
  const { sum, difference } = checkOf(draft, notation.read)
  const money = (value: number) => mask(formatCurrency(value, draft.currency, notation.locale))
  return (
    <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 text-sm" aria-live="polite">
      <span>{t('purchaseItems.sum', { amount: money(sum) })}</span>
      {difference !== null && (
        <span className={`inline-flex items-center gap-1.5 ${difference === 0 ? GOOD : WARN}`}>
          {difference === 0 ? <Check size={16} aria-hidden="true" /> : <AlertTriangle size={16} aria-hidden="true" />}
          {difference === 0
            ? t('purchaseItems.matches')
            : t(difference > 0 ? 'purchaseItems.short' : 'purchaseItems.over', { amount: money(Math.abs(difference)) })}
        </span>
      )}
    </div>
  )
}

/** Opens the items from the transaction's own dialog, the way in on a phone. */
export function PurchaseItemsButton({ transaction }: { transaction: Transaction }) {
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)
  if (transaction.is_shared || transaction.virtual) return null
  return (
    <>
      <Button type="button" variant="outline" className="h-11 w-full sm:h-9" onClick={() => setOpen(true)}>
        <ShoppingBasket />{t('purchaseItems.title')}
      </Button>
      <PurchaseItemsDialog transaction={open ? transaction : null} onClose={() => setOpen(false)} />
    </>
  )
}

/** The mark on a transaction that has items: a click opens them, not the transaction. */
export function PurchaseItemsMark({ transaction, onOpen }: { transaction: Transaction; onOpen: (transaction: Transaction) => void }) {
  const { t } = useTranslation()
  return (
    <Hint label={t('purchaseItems.title')}>
      <button
        type="button"
        aria-label={t('purchaseItems.title')}
        onClick={(event) => { event.stopPropagation(); onOpen(transaction) }}
        // The target grows past the icon without making the row taller.
        className="relative shrink-0 rounded-sm text-muted-foreground transition-colors before:absolute before:-inset-3 before:content-[''] hover:text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/50"
      >
        <ShoppingBasket size={14} />
      </button>
    </Hint>
  )
}
