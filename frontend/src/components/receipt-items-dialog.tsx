// What was read from a receipt still in the queue (ADR F0039), to check
// against its photo and correct before the transaction arrives.
import { useState } from 'react'
import { useMutation } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'

import { CheckLine, PurchaseItemsEditor } from '@/components/purchase-items-editor'
import { ReceiptThumbnail } from '@/components/receipt-photos'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { useWorkspace } from '@/contexts/workspace-context'
import { useAmountNotation } from '@/hooks/use-amount-reader'
import { useReceiptsChanged } from '@/hooks/use-receipt-queue'
import { contentOf, draftOf, type Draft, type PurchaseItemsContent } from '@/lib/purchase-items'
import { receiptError, receiptQueueApi, type QueuedReceipt } from '@/lib/receipt-queue'

/** `receipt` is the one that was opened: a refetch never changes a line under the person's hands. */
export function ReceiptItemsDialog({ receipt, name, onClose }: {
  receipt: QueuedReceipt | null
  name: string
  onClose: () => void
}) {
  const [dirty, setDirty] = useState(false)
  // Closing with something unsaved asks first.
  const [leaving, setLeaving] = useState(false)
  const close = () => {
    setDirty(false)
    setLeaving(false)
    onClose()
  }
  return (
    <Dialog open={!!receipt} onOpenChange={(open) => { if (!open) { if (dirty) setLeaving(true); else close() } }}>
      <DialogContent className="flex h-dvh max-h-dvh max-w-none flex-col gap-0 rounded-none p-0 sm:h-auto sm:max-h-[calc(100dvh-2rem)] sm:max-w-3xl sm:rounded-lg">
        {receipt && (
          <Items key={receipt.id} receipt={receipt} name={name} leaving={leaving} onStay={() => setLeaving(false)} onDirty={setDirty} onClose={close} />
        )}
      </DialogContent>
    </Dialog>
  )
}

function Items({ receipt, name, leaving, onStay, onDirty, onClose }: {
  receipt: QueuedReceipt
  name: string
  leaving: boolean
  onStay: () => void
  onDirty: (dirty: boolean) => void
  onClose: () => void
}) {
  const { t } = useTranslation()
  const { canWrite } = useWorkspace()
  const notation = useAmountNotation()
  const changed = useReceiptsChanged()
  const [seed] = useState(() => draftOf({
    ...(receipt.items ?? { items: [], total: receipt.total, discount: '0', extra: '0' }),
    currency: receipt.currency ?? 'BRL',
  }, notation.locale))
  const [edited, setEdited] = useState<Draft | null>(null)
  const [open, setOpen] = useState<string | null>(null)
  const draft = edited ?? seed
  const content = contentOf(draft, notation.read)

  const save = useMutation({
    mutationFn: (next: PurchaseItemsContent) => receiptQueueApi.saveItems(receipt.id, next),
    onSuccess: () => {
      toast.success(t('purchaseItems.saved'))
      onClose()
    },
    onError: (error) => toast.error(receiptError(t, error)),
    onSettled: changed,
  })

  return (
    <>
      <DialogHeader className="border-b px-4 py-4 text-start sm:px-6">
        <DialogTitle className="pe-8">{t('purchaseItems.title')}</DialogTitle>
        <DialogDescription className="pe-8 break-words">{name}</DialogDescription>
      </DialogHeader>
      <div className="min-h-0 flex-1 space-y-5 overflow-y-auto px-4 py-4 sm:px-6">
        <ReceiptThumbnail receipt={receipt} name={name} />
        <PurchaseItemsEditor
          draft={draft}
          notation={notation}
          locked={!canWrite || save.isPending}
          canWrite={canWrite}
          empty={t('purchaseItems.emptyByHand')}
          open={open}
          onOpen={setOpen}
          onChange={(next) => { setEdited(next); onDirty(true) }}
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
            <Button type="button" variant="outline" className="h-11 sm:h-9" onClick={onClose}>{t(edited ? 'common.cancel' : 'common.close')}</Button>
            {canWrite && (
              <Button type="button" className="h-11 sm:h-9" disabled={!edited || !content || save.isPending} onClick={() => content && save.mutate(content)}>
                {save.isPending ? t('common.loading') : t('common.save')}
              </Button>
            )}
          </div>
        )}
      </div>
    </>
  )
}
