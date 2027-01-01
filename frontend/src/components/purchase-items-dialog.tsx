// The items of a purchase (ADR F0035), in a screen of their own: the photos
// of the receipt, what was read from them, and whether it adds up.
import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { AlertTriangle, ShoppingBasket } from 'lucide-react'
import { toast } from 'sonner'

import { CheckLine, PurchaseItemsEditor } from '@/components/purchase-items-editor'
import { PurchaseReceiptPhotos } from '@/components/purchase-receipt-photos'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Skeleton } from '@/components/ui/skeleton'
import { Hint } from '@/components/ui/tooltip'
import { useWorkspace } from '@/contexts/workspace-context'
import { useAmountNotation } from '@/hooks/use-amount-reader'
import { useDateLocale, useDisplayLocale } from '@/hooks/use-display-locale'
import { useDocumentAiStatus } from '@/hooks/use-document-extraction'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { usePurchaseItems } from '@/hooks/use-purchase-items'
import { formatCurrency } from '@/lib/format'
import {
  contentOf, draftOf, isReading, PURCHASE_ITEMS_KEY, purchaseItemsApi, purchaseItemsError, readErrorMessage,
  type Draft, type PurchaseItems, type PurchaseItemsContent,
} from '@/lib/purchase-items'
import type { Transaction } from '@/types'

/** What the screen needs of a transaction; the receipt queue has no more than this. */
export type PurchaseOf =
  Pick<Transaction, 'id' | 'description' | 'date' | 'amount' | 'currency'> & Partial<Pick<Transaction, 'payee' | 'payee_name'>>

export function PurchaseItemsDialog({ transaction, onClose, onNote }: {
  transaction: PurchaseOf | null
  onClose: () => void
  /** Saving left this note on a transaction that had none (ADR F0070). */
  onNote?: (note: string) => void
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
            onNote={onNote}
          />
        )}
      </DialogContent>
    </Dialog>
  )
}

interface ScreenProps {
  transaction: PurchaseOf
  leaving: boolean
  onStay: () => void
  onDirty: (dirty: boolean) => void
  onClose: () => void
  onNote?: (note: string) => void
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

function Screen({ transaction, data, leaving, onStay, onDirty, onClose, onNote }: ScreenProps & { data: PurchaseItems }) {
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
      if (next.note) onNote?.(next.note)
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

        <PurchaseItemsEditor
          draft={draft}
          notation={notation}
          locked={locked}
          canWrite={canWrite}
          empty={reading ? null : t(canRead ? 'purchaseItems.empty' : 'purchaseItems.emptyByHand')}
          open={open}
          onOpen={setOpen}
          onChange={change}
        />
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

/** Opens the items from the transaction's own dialog, the way in on a phone. */
export function PurchaseItemsButton({ transaction, onNote }: { transaction: Transaction; onNote?: (note: string) => void }) {
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)
  if (transaction.is_shared || transaction.virtual) return null
  return (
    <>
      <Button type="button" variant="outline" className="h-11 w-full sm:h-9" onClick={() => setOpen(true)}>
        <ShoppingBasket />{t('purchaseItems.title')}
      </Button>
      <PurchaseItemsDialog transaction={open ? transaction : null} onClose={() => setOpen(false)} onNote={onNote} />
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
