// Receipts sent before their transaction arrives (ADR F0039): what needs the
// person first, then what waits by itself, then what was linked lately.
import { useState } from 'react'
import { useMutation } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link2, Loader2, RotateCcw, Search, Trash2, Undo2 } from 'lucide-react'
import { toast } from 'sonner'

import { DeleteConfirmationDialog } from '@/components/delete-confirmation-dialog'
import { PageHeader } from '@/components/page-header'
import { ReceiptThumbnail } from '@/components/receipt-photos'
import { CandidateList, ReceiptResolveDialog } from '@/components/receipt-resolve-dialog'
import { ReceiptSendPanel } from '@/components/receipt-send-panel'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { useWorkspace } from '@/contexts/workspace-context'
import { useDateLocale, useDisplayLocale } from '@/hooks/use-display-locale'
import { useDocumentAiStatus } from '@/hooks/use-document-extraction'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { useReceiptQueue, useReceiptsChanged } from '@/hooks/use-receipt-queue'
import { formatCurrency } from '@/lib/format'
import { groupReceipts, isReceiptReading, receiptError, receiptErrorMessage, receiptQueueApi, type QueuedReceipt } from '@/lib/receipt-queue'

type Action = { id: string } & ({ do: 'link'; transactionId: string } | { do: 'retry' | 'undo' | 'discard' })

function ReceiptCard({ receipt, canWrite, busy, onAct, onChoose, onDiscard }: {
  receipt: QueuedReceipt
  canWrite: boolean
  busy: boolean
  onAct: (action: Action) => void
  onChoose: () => void
  onDiscard: () => void
}) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const dateLocale = useDateLocale()
  const { mask } = usePrivacyMode()
  const day = (iso: string) => new Date(`${iso.slice(0, 10)}T12:00:00`).toLocaleDateString(dateLocale)
  const reading = isReceiptReading(receipt)
  const name = receipt.merchant ?? (reading || receipt.status === 'failed' ? receipt.files[0].name : t('receipts.unnamed'))
  const linked = receipt.transaction
  const facts = [
    receipt.purchased_on && day(receipt.purchased_on),
    receipt.item_count > 0 && t('receipts.items', { number: receipt.item_count }),
    receipt.card_digits && t('receipts.card', { digits: receipt.card_digits }),
  ].filter(Boolean)

  let line: string
  if (receipt.status === 'failed') line = receiptErrorMessage(t, receipt.error_code)
  else if (receipt.status === 'review') line = t(`receipts.reasons.${receipt.reason ?? 'unconfirmed'}`)
  else if (reading) line = t('receipts.reading')
  else if (receipt.status === 'linked') {
    line = linked
      ? `${t(receipt.linked_by === 'auto' ? 'receipts.linkedAuto' : 'receipts.linkedByHand', { name: linked.description })} · ${day(linked.date)} · ${linked.account_name}`
      // Its transaction was deleted: the next search puts it back in the queue.
      : t('receipts.waitingHint')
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
          <p className="mt-1 flex items-center gap-1.5 text-sm text-muted-foreground">
            {reading && <Loader2 size={14} className="shrink-0 animate-spin" aria-hidden="true" />}
            <span className="min-w-0 break-words">{line}</span>
          </p>
          {receipt.items_state && (
            <p className="text-xs text-muted-foreground">{t(`receipts.itemsState.${receipt.items_state}`)}</p>
          )}
        </div>
      </div>
      {canWrite && receipt.status === 'review' && receipt.candidates.length > 0 && (
        <CandidateList
          candidates={receipt.candidates} busy={busy}
          onPick={(transactionId) => onAct({ id: receipt.id, do: 'link', transactionId })}
        />
      )}
      {canWrite && receipt.status !== 'linking' && (
        <div className="flex flex-wrap gap-2">
          {receipt.status === 'failed' && (
            <Button variant="outline" className="h-11 sm:h-8" disabled={busy} onClick={() => onAct({ id: receipt.id, do: 'retry' })}>
              <RotateCcw />{t('documentAi.retry')}
            </Button>
          )}
          {!reading && receipt.status !== 'linked' && (
            <Button variant="outline" className="h-11 sm:h-8" disabled={busy} onClick={onChoose}>
              {receipt.candidates.length ? <Search /> : <Link2 />}
              {t(receipt.candidates.length ? 'receipts.chooseAnother' : 'receipts.chooseTransaction')}
            </Button>
          )}
          {receipt.status === 'linked' ? (
            <Button variant="outline" className="h-11 sm:h-8" disabled={busy} onClick={() => onAct({ id: receipt.id, do: 'undo' })}>
              <Undo2 className="rtl:-scale-x-100" />{t('receipts.undo')}
            </Button>
          ) : (
            <Button variant="ghost" className="h-11 sm:h-8" disabled={busy} onClick={onDiscard}>
              <Trash2 />{t('receipts.discard')}
            </Button>
          )}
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
  const [choosing, setChoosing] = useState<string | null>(null)
  const [discarding, setDiscarding] = useState<string | null>(null)

  const act = useMutation({
    mutationFn: async (action: Action) => {
      if (action.do === 'link') await receiptQueueApi.link(action.id, action.transactionId)
      else await receiptQueueApi[action.do](action.id)
    },
    onSuccess: (_, action) => {
      if (action.do === 'link') toast.success(t('documentAi.receipt.attached'))
      setChoosing(null)
      setDiscarding(null)
    },
    onError: (error) => toast.error(receiptError(t, error)),
    // Refused or not, what is on screen may be out of date.
    onSettled: changed,
  })

  const receipts = data?.receipts ?? []
  const groups = groupReceipts(receipts)
  const notReady = reader.status && !reader.enabled ? 'not_configured' : reader.status?.vision === 'no' ? 'vision_required' : null

  return (
    <div className="space-y-6">
      <PageHeader section={t('nav.groupAccounts')} title={t('receipts.title')} />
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
      ) : receipts.length === 0 ? (
        <p className="rounded-xl border bg-card p-6 text-center text-sm text-muted-foreground">{t('receipts.empty')}</p>
      ) : (
        (['review', 'waiting', 'linked'] as const).map((group) => groups[group].length > 0 && (
          <section key={group} aria-labelledby={`receipts-${group}`} className="space-y-2">
            <h2 id={`receipts-${group}`} className="text-sm font-medium">
              {t(`receipts.groups.${group}`)} <span className="text-muted-foreground tabular-nums">{groups[group].length}</span>
            </h2>
            <ul className="divide-y rounded-xl border bg-card">
              {groups[group].map((receipt) => (
                <ReceiptCard
                  key={receipt.id} receipt={receipt} canWrite={canWrite} busy={act.isPending} onAct={act.mutate}
                  onChoose={() => setChoosing(receipt.id)} onDiscard={() => setDiscarding(receipt.id)}
                />
              ))}
            </ul>
            {group === 'linked' && <p className="text-xs text-muted-foreground">{t('receipts.linkedHint')}</p>}
          </section>
        ))
      )}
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
