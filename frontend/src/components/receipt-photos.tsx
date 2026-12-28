// A queued receipt's photos (ADR F0039): the first as a tile, all of them when it opens.
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ChevronLeft, ChevronRight, FileText, Loader2, ReceiptText } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { useReceiptFileUrl } from '@/hooks/use-receipt-queue'
import type { QueuedReceipt } from '@/lib/receipt-queue'

function Viewer({ receipt, name }: { receipt: QueuedReceipt; name: string }) {
  const { t } = useTranslation()
  const [position, setPosition] = useState(0)
  const url = useReceiptFileUrl(receipt.id, position)
  const file = receipt.files[position]
  return (
    <DialogContent className="flex max-h-[calc(100dvh-2rem)] flex-col sm:max-w-3xl">
      <DialogHeader>
        <DialogTitle className="pe-8 text-base break-words">{name}</DialogTitle>
        <DialogDescription className="tabular-nums">{position + 1} / {receipt.files.length}</DialogDescription>
      </DialogHeader>
      <div className="min-h-0 flex-1 overflow-auto">
        {!url ? (
          <Loader2 className="mx-auto my-12 animate-spin text-muted-foreground" aria-label={t('common.loading')} />
        ) : file.content_type === 'application/pdf' ? (
          <iframe src={url} title={file.name} className="h-[70dvh] w-full rounded-md border" />
        ) : (
          <img src={url} alt={file.name} className="w-full" />
        )}
      </div>
      {receipt.files.length > 1 && (
        <div className="flex justify-between gap-2">
          <Button variant="outline" className="h-11 sm:h-9" disabled={position === 0} onClick={() => setPosition(position - 1)}>
            <ChevronLeft className="rtl:rotate-180" />{t('common.previous')}
          </Button>
          <Button variant="outline" className="h-11 sm:h-9" disabled={position === receipt.files.length - 1} onClick={() => setPosition(position + 1)}>
            {t('common.next')}<ChevronRight className="rtl:rotate-180" />
          </Button>
        </div>
      )}
    </DialogContent>
  )
}

export function ReceiptThumbnail({ receipt, name }: { receipt: QueuedReceipt; name: string }) {
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)
  const isImage = receipt.files[0]?.content_type.startsWith('image/')
  const url = useReceiptFileUrl(receipt.id, isImage ? 0 : null)
  // Sent by another app, which read it and kept the photo (ADR F0045).
  if (receipt.files.length === 0) {
    return (
      <div className="flex h-16 w-16 shrink-0 items-center justify-center rounded-lg border bg-muted/50">
        <ReceiptText size={22} className="text-muted-foreground" aria-hidden="true" />
      </div>
    )
  }
  return (
    <>
      <button
        type="button"
        aria-label={`${t('common.view')}: ${name}`}
        onClick={() => setOpen(true)}
        className="relative flex h-16 w-16 shrink-0 items-center justify-center overflow-hidden rounded-lg border bg-muted/50 transition-opacity hover:opacity-80 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/50"
      >
        {url
          ? <img src={url} alt="" className="h-full w-full object-cover" />
          : <FileText size={22} className="text-muted-foreground" aria-hidden="true" />}
        {receipt.files.length > 1 && (
          <span aria-hidden="true" className="absolute bottom-0.5 end-0.5 rounded bg-background/90 px-1 text-xs tabular-nums text-foreground">
            {receipt.files.length}
          </span>
        )}
      </button>
      <Dialog open={open} onOpenChange={setOpen}>
        {open && <Viewer receipt={receipt} name={name} />}
      </Dialog>
    </>
  )
}
