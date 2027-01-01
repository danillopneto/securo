// Receipts sent before their transaction arrives (ADR F0039): in the queue, what needs
// the person first, then what waits by itself; what was linked lately has its own tab.
import { useState, type ReactNode } from 'react'
import { useMutation } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link, useSearchParams } from 'react-router-dom'
import { AlertTriangle, Link2, Loader2, RotateCcw, Search, ShoppingBasket, Trash2, Undo2 } from 'lucide-react'
import { toast } from 'sonner'

import { DeleteConfirmationDialog } from '@/components/delete-confirmation-dialog'
import { PageHeader } from '@/components/page-header'
import { PurchaseItemsDialog } from '@/components/purchase-items-dialog'
import { ReceiptItemsDialog } from '@/components/receipt-items-dialog'
import { ReceiptThumbnail } from '@/components/receipt-photos'
import { CandidateList, ReceiptResolveDialog } from '@/components/receipt-resolve-dialog'
import { ReceiptSendPanel } from '@/components/receipt-send-panel'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { useWorkspace } from '@/contexts/workspace-context'
import { useDateLocale, useDisplayLocale } from '@/hooks/use-display-locale'
import { useDocumentAiStatus } from '@/hooks/use-document-extraction'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { useReceiptQueue, useReceiptsChanged } from '@/hooks/use-receipt-queue'
import { formatCurrency } from '@/lib/format'
import { groupReceipts, isReceiptReading, receiptError, receiptErrorMessage, receiptQueueApi, type QueuedReceipt } from '@/lib/receipt-queue'

type Action = { id: string } & ({ do: 'link'; transactionId: string } | { do: 'retry' | 'undo' | 'discard' })

/** Stands for the name in a translated sentence, so a link can take its place. */
const NAME_SPOT = '\uE000'

function useReceiptName() {
  const { t } = useTranslation()
  return (receipt: QueuedReceipt) =>
    receipt.merchant ?? (isReceiptReading(receipt) || receipt.status === 'failed' ? receipt.files[0]?.name : null) ?? t('receipts.unnamed')
}

function ReceiptCard({ receipt, canWrite, busy, onAct, onItems, onChoose, onDiscard }: {
  receipt: QueuedReceipt
  canWrite: boolean
  busy: boolean
  onAct: (action: Action) => void
  onItems: () => void
  onChoose: () => void
  onDiscard: () => void
}) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const dateLocale = useDateLocale()
  const { mask } = usePrivacyMode()
  const day = (iso: string) => new Date(`${iso.slice(0, 10)}T12:00:00`).toLocaleDateString(dateLocale)
  const reading = isReceiptReading(receipt)
  const name = useReceiptName()(receipt)
  const linked = receipt.transaction
  const open = receipt.status === 'waiting' || receipt.status === 'review'
  // Someone who can write may type the items of a receipt that lists none.
  const showsItems = open ? canWrite || receipt.item_count > 0 : !!linked
  const unsaved = receipt.items_state === 'proposed'
  const facts = [
    receipt.purchased_on && day(receipt.purchased_on),
    receipt.card_digits && t('receipts.card', { digits: receipt.card_digits }),
  ].filter(Boolean)

  let line: ReactNode
  if (receipt.status === 'failed') line = receiptErrorMessage(t, receipt.error_code)
  else if (receipt.status === 'review') line = t(`receipts.reasons.${receipt.reason ?? 'unconfirmed'}`)
  else if (reading) line = t('receipts.reading')
  else if (receipt.status === 'linked') {
    if (linked) {
      // The sentence around the name, which opens the transaction whatever its month.
      const [before, after] = t(receipt.linked_by === 'auto' ? 'receipts.linkedAuto' : 'receipts.linkedByHand', { name: NAME_SPOT }).split(NAME_SPOT)
      line = (
        <>
          {before}
          <Link
            to={`/transactions?open=${encodeURIComponent(linked.transaction_id)}`}
            className="rounded-sm font-medium text-primary underline underline-offset-4 focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
          >
            {linked.description}
          </Link>
          {after} · {day(linked.date)} · {linked.account_name}
        </>
      )
    // Its transaction was deleted: the next search puts it back in the queue.
    } else line = t('receipts.waitingHint')
  } else line = t('receipts.waitingHint')

  return (
    <li className="space-y-3 p-4">
      <div className="flex gap-3">
        <ReceiptThumbnail receipt={receipt} name={name} />
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-baseline justify-between gap-x-3">
            <p className="min-w-0 text-sm font-medium break-words">{name}</p>
            {receipt.total && (
              <span className="text-sm font-medium tabular-nums">
                {mask(formatCurrency(Number(receipt.total), receipt.currency ?? linked?.currency ?? 'BRL', locale))}
              </span>
            )}
          </div>
          {facts.length > 0 && <p className="text-xs text-muted-foreground">{facts.join(' · ')}</p>}
          {open && receipt.items && (
            <p className="line-clamp-2 text-xs break-words text-muted-foreground">
              {receipt.items.items.map((item) => item.description).join(', ')}
            </p>
          )}
          <p className="mt-1 flex items-center gap-1.5 text-sm text-muted-foreground">
            {reading && <Loader2 size={14} className="shrink-0 animate-spin" aria-hidden="true" />}
            <span className="min-w-0 break-words">{line}</span>
          </p>
          {receipt.items_state === 'saved' && (
            <p className="text-xs text-muted-foreground">{t('receipts.itemsState.saved')}</p>
          )}
        </div>
      </div>
      {unsaved && (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2 rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-sm text-amber-800 dark:text-amber-200">
          <AlertTriangle size={16} className="shrink-0" aria-hidden="true" />
          <span className="min-w-0 flex-1 basis-52 break-words">{t('receipts.itemsState.proposed')}</span>
          {canWrite && (
            <Button className="h-11 sm:h-8" onClick={onItems}>
              <ShoppingBasket />{t('receipts.checkItems')}
            </Button>
          )}
        </div>
      )}
      {canWrite && receipt.status === 'review' && receipt.candidates.length > 0 && (
        <CandidateList
          candidates={receipt.candidates} busy={busy}
          onPick={(transactionId) => onAct({ id: receipt.id, do: 'link', transactionId })}
        />
      )}
      {(showsItems || (canWrite && receipt.status !== 'linking')) && (
        <div className="flex flex-wrap gap-2">
          {showsItems && !(unsaved && canWrite) && (
            <Button variant="outline" className="h-11 sm:h-8" onClick={onItems}>
              <ShoppingBasket />
              {open && receipt.item_count > 0 ? t('receipts.items', { number: receipt.item_count }) : t('purchaseItems.items')}
            </Button>
          )}
          {canWrite && receipt.status === 'failed' && (
            <Button variant="outline" className="h-11 sm:h-8" disabled={busy} onClick={() => onAct({ id: receipt.id, do: 'retry' })}>
              <RotateCcw />{t('documentAi.retry')}
            </Button>
          )}
          {canWrite && (open || receipt.status === 'failed') && (
            <Button variant="outline" className="h-11 sm:h-8" disabled={busy} onClick={onChoose}>
              {receipt.candidates.length ? <Search /> : <Link2 />}
              {t(receipt.candidates.length ? 'receipts.chooseAnother' : 'receipts.chooseTransaction')}
            </Button>
          )}
          {canWrite && receipt.status !== 'linking' && (receipt.status === 'linked' ? (
            <Button variant="outline" className="h-11 sm:h-8" disabled={busy} onClick={() => onAct({ id: receipt.id, do: 'undo' })}>
              <Undo2 className="rtl:-scale-x-100" />{t('receipts.undo')}
            </Button>
          ) : (
            <Button variant="ghost" className="h-11 sm:h-8" disabled={busy} onClick={onDiscard}>
              <Trash2 />{t('receipts.discard')}
            </Button>
          ))}
        </div>
      )}
    </li>
  )
}

export default function ReceiptsPage() {
  const { t } = useTranslation()
  const { canWrite } = useWorkspace()
  const reader = useDocumentAiStatus()
  const { data, isLoading, isError, refetch } = useReceiptQueue(reader.available)
  const changed = useReceiptsChanged()
  const nameOf = useReceiptName()
  const [params, setParams] = useSearchParams()
  const tab = params.get('tab') === 'linked' ? 'linked' : 'queue'
  const [showing, setShowing] = useState<QueuedReceipt | null>(null)
  const [choosing, setChoosing] = useState<string | null>(null)
  const [discarding, setDiscarding] = useState<string | null>(null)

  const act = useMutation({
    mutationFn: async (action: Action) => {
      if (action.do === 'link') return await receiptQueueApi.link(action.id, action.transactionId)
      await receiptQueueApi[action.do](action.id)
    },
    onSuccess: (linked, action) => {
      if (action.do === 'link') {
        // The receipt leaves this tab: what is still to do is said here too.
        const attached = t('documentAi.receipt.attached')
        if (linked?.items_state === 'proposed') toast.success(attached, { description: t('receipts.itemsState.proposed') })
        else toast.success(attached)
      }
      setChoosing(null)
      setDiscarding(null)
    },
    onError: (error) => toast.error(receiptError(t, error)),
    // Refused or not, what is on screen may be out of date.
    onSettled: changed,
  })

  const receipts = data?.receipts ?? []
  const groups = groupReceipts(receipts)
  const list = (group: QueuedReceipt[]) => (
    <ul className="divide-y rounded-xl border bg-card">
      {group.map((receipt) => (
        <ReceiptCard
          key={receipt.id} receipt={receipt} canWrite={canWrite} busy={act.isPending} onAct={act.mutate}
          onItems={() => setShowing(receipt)}
          onChoose={() => setChoosing(receipt.id)} onDiscard={() => setDiscarding(receipt.id)}
        />
      ))}
    </ul>
  )
  const none = (text: string) => <p className="rounded-xl border bg-card p-6 text-center text-sm text-muted-foreground">{text}</p>
  const notReady = reader.status && !reader.enabled ? 'not_configured' : reader.status?.vision === 'no' ? 'vision_required' : null

  return (
    <div className="space-y-6">
      <PageHeader section={t('nav.groupShopping')} title={t('receipts.title')} />
      {notReady ? (
        <p role="status" className="rounded-xl border bg-card p-4 text-sm text-muted-foreground">
          {t(`documentAi.errors.${notReady}`)}
        </p>
      ) : canWrite && <ReceiptSendPanel maxPhotos={data?.max_photos ?? 10} />}
      {isLoading ? (
        <Skeleton className="h-40 rounded-xl" />
      ) : isError ? (
        <div role="alert" className="flex flex-wrap items-center gap-3 rounded-xl border bg-card p-4 text-sm">
          {t('common.error')}
          <Button variant="outline" size="sm" onClick={() => refetch()}>{t('common.retry')}</Button>
        </div>
      ) : (
        <Tabs value={tab} onValueChange={(value) => setParams(value === 'linked' ? { tab: value } : {}, { replace: true })} className="gap-4">
          <TabsList variant="line" aria-label={t('receipts.title')} className="h-11! sm:h-9!">
            {([['queue', groups.review.length + groups.waiting.length], ['linked', groups.linked.length]] as const).map(([value, count]) => (
              <TabsTrigger key={value} value={value} className="flex-none cursor-pointer px-3 after:bg-primary">
                {t(value === 'queue' ? 'receipts.queueTab' : 'receipts.groups.linked')}
                <span className="text-muted-foreground tabular-nums">{count}</span>
              </TabsTrigger>
            ))}
          </TabsList>
          <TabsContent value="queue" className="min-w-0 space-y-6">
            {(['review', 'waiting'] as const).map((group) => groups[group].length > 0 && (
              <section key={group} aria-labelledby={`receipts-${group}`} className="space-y-2">
                <h2 id={`receipts-${group}`} className="text-sm font-medium">
                  {t(`receipts.groups.${group}`)} <span className="text-muted-foreground tabular-nums">{groups[group].length}</span>
                </h2>
                {list(groups[group])}
              </section>
            ))}
            {!groups.review.length && !groups.waiting.length && none(t('receipts.empty'))}
          </TabsContent>
          <TabsContent value="linked" className="min-w-0 space-y-2">
            {groups.linked.length ? list(groups.linked) : none(t('receipts.linkedEmpty'))}
            <p className="text-xs text-muted-foreground">{t('receipts.linkedHint')}</p>
          </TabsContent>
        </Tabs>
      )}
      <ReceiptItemsDialog
        receipt={showing?.transaction ? null : showing}
        name={showing ? nameOf(showing) : ''}
        onClose={() => setShowing(null)}
      />
      {/* Once attached, the items are the transaction's. */}
      <PurchaseItemsDialog
        transaction={showing?.transaction ? { ...showing.transaction, id: showing.transaction.transaction_id, amount: Number(showing.transaction.amount) } : null}
        onClose={() => { setShowing(null); changed() }}
      />
      <ReceiptResolveDialog
        receipt={receipts.find((receipt) => receipt.id === choosing) ?? null}
        busy={act.isPending}
        onPick={(transactionId) => choosing && act.mutate({ id: choosing, do: 'link', transactionId })}
        onDone={() => { setChoosing(null); changed() }}
        onClose={() => setChoosing(null)}
      />
      <DeleteConfirmationDialog
        open={!!discarding}
        title={t('receipts.discard')}
        description={t('receipts.discardText')}
        confirmLabel={t('receipts.discard')}
        isPending={act.isPending}
        onClose={() => setDiscarding(null)}
        onConfirm={() => discarding && act.mutate({ id: discarding, do: 'discard' })}
      />
    </div>
  )
}
