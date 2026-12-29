// Sending receipts to the queue (ADR F0039): photos are gathered first, then
// sent as one receipt each or as one long receipt.
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Camera, ImagePlus, Loader2, Send, X } from 'lucide-react'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import { Hint } from '@/components/ui/tooltip'
import { useReceiptsChanged } from '@/hooks/use-receipt-queue'
import { PHOTO_TYPES } from '@/lib/purchase-items'
import { receiptError, receiptErrorMessage, receiptQueueApi } from '@/lib/receipt-queue'

export function ReceiptSendPanel({ maxPhotos }: { maxPhotos: number }) {
  const { t } = useTranslation()
  const changed = useReceiptsChanged()
  const picker = useRef<HTMLInputElement>(null)
  const camera = useRef<HTMLInputElement>(null)
  const [photos, setPhotos] = useState<File[]>([])
  const [together, setTogether] = useState(false)
  const [sending, setSending] = useState(false)

  const add = (input: HTMLInputElement) => {
    const files = Array.from(input.files ?? [])
    input.value = ''
    const readable = files.filter((file) => PHOTO_TYPES.includes(file.type))
    if (readable.length < files.length) toast.error(t('documentAi.errors.unsupported_file'))
    setPhotos((before) => [...before, ...readable])
  }

  const send = async () => {
    const receipts = together ? [photos] : photos.map((photo) => [photo])
    if (together && photos.length > maxPhotos) {
      toast.error(receiptErrorMessage(t, 'too_many_photos'))
      return
    }
    setSending(true)
    const refused: File[] = []
    let sent = 0
    // One at a time: a phone's connection carries one photo better than ten.
    for (const receipt of receipts) {
      try {
        await receiptQueueApi.send(receipt)
        sent += 1
      } catch (error) {
        refused.push(...receipt)
        toast.error(receiptError(t, error), { description: receipt[0].name })
      }
    }
    setSending(false)
    // What was refused stays, to be tried again or taken out.
    setPhotos(refused)
    if (!refused.length) setTogether(false)
    if (sent) {
      toast.success(t('receipts.sent', { number: sent }))
      changed()
    }
  }

  return (
    <section aria-label={t('receipts.title')} className="space-y-3 rounded-xl border bg-card p-4">
      <p className="text-sm text-muted-foreground">{t('receipts.sendHint')}</p>
      <input ref={picker} type="file" multiple className="hidden" accept={PHOTO_TYPES.join(',')}
        aria-label={t('receipts.choose')} onChange={(event) => add(event.target)} />
      <input ref={camera} type="file" className="hidden" accept="image/*" capture="environment"
        aria-label={t('documentAi.receipt.takePhoto')} onChange={(event) => add(event.target)} />
      <div className="flex flex-wrap gap-2">
        <Button variant="outline" className="h-11 sm:h-9" disabled={sending} onClick={() => picker.current?.click()}>
          <ImagePlus />{t('receipts.choose')}
        </Button>
        {/* A computer has no camera for `capture`: it would open the same file picker. */}
        <Button variant="outline" className="h-11 pointer-fine:hidden sm:h-9" disabled={sending} onClick={() => camera.current?.click()}>
          <Camera />{t('documentAi.receipt.takePhoto')}
        </Button>
      </div>
      {photos.length > 0 && (
        <>
          <ul className="divide-y rounded-lg border">
            {photos.map((photo, index) => (
              <li key={`${index}-${photo.name}`} className="flex items-center gap-2 ps-3">
                <span className="min-w-0 flex-1 text-sm break-all">{photo.name}</span>
                <Hint label={t('common.remove')}>
                  <button
                    type="button"
                    aria-label={`${t('common.remove')}: ${photo.name}`}
                    disabled={sending}
                    onClick={() => setPhotos(photos.filter((_, other) => other !== index))}
                    className="inline-flex h-11 w-11 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-accent hover:text-accent-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/50 disabled:pointer-events-none disabled:opacity-40"
                  >
                    <X size={16} />
                  </button>
                </Hint>
              </li>
            ))}
          </ul>
          {photos.length > 1 && (
            <fieldset className="space-y-1" disabled={sending}>
              <legend className="sr-only">{t('receipts.title')}</legend>
              {[false, true].map((one) => (
                <label key={String(one)} className="flex min-h-11 items-center gap-2 text-sm sm:min-h-8">
                  <input type="radio" name="receipt-photos" className="h-4 w-4 accent-primary"
                    checked={together === one} onChange={() => setTogether(one)} />
                  {t(one ? 'receipts.samePurchase' : 'receipts.onePerPhoto')}
                </label>
              ))}
              {together && <p className="text-xs text-muted-foreground">{t('receipts.samePurchaseHint')}</p>}
            </fieldset>
          )}
          <Button className="h-11 sm:h-9" disabled={sending} onClick={send}>
            {sending ? <Loader2 className="animate-spin" /> : <Send className="rtl:-scale-x-100" />}
            {t('receipts.sendCount', { number: together ? 1 : photos.length })}
          </Button>
        </>
      )}
    </section>
  )
}
