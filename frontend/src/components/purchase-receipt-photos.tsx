// The photos of a purchase's receipt (ADR F0035): the transaction's own
// attachments, in the order they are read.
import { useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { ChevronLeft, ChevronRight, FileText, ImagePlus, Loader2, ScanLine, Trash2 } from 'lucide-react'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Hint } from '@/components/ui/tooltip'
import { settings as settingsApi, transactions as transactionsApi } from '@/lib/api'
import { errorFromResponse } from '@/hooks/use-document-extraction'
import { MAX_PHOTOS, PHOTO_TYPES } from '@/lib/purchase-items'
import type { Attachment } from '@/types'

const ICON_BUTTON =
  'inline-flex h-11 w-9 items-center justify-center rounded-md text-muted-foreground transition-colors ' +
  'hover:bg-accent hover:text-accent-foreground focus-visible:outline-none focus-visible:ring-2 ' +
  'focus-visible:ring-ring/50 disabled:pointer-events-none disabled:opacity-40 sm:h-8'

/** The file's address while it is on screen. */
function useFileUrl(transactionId: string, attachmentId: string | undefined): string | null {
  const [loaded, setLoaded] = useState<{ id: string; url: string } | null>(null)
  useEffect(() => {
    if (!attachmentId) return
    let url: string | null = null
    let gone = false
    transactionsApi.attachments.downloadUrl(transactionId, attachmentId).then((created) => {
      if (gone) return URL.revokeObjectURL(created)
      url = created
      setLoaded({ id: attachmentId, url: created })
    }).catch(() => undefined) // the tile keeps its icon
    return () => {
      gone = true
      if (url) URL.revokeObjectURL(url)
    }
  }, [transactionId, attachmentId])
  return loaded && loaded.id === attachmentId ? loaded.url : null
}

function Thumbnail({ transactionId, photo }: { transactionId: string; photo: Attachment }) {
  const isImage = photo.content_type.startsWith('image/')
  const url = useFileUrl(transactionId, isImage ? photo.id : undefined)
  return url
    ? <img src={url} alt="" className="h-full w-full object-cover" />
    : <FileText size={24} className="text-muted-foreground" aria-hidden="true" />
}

function PhotoView({ transactionId, photo, canDelete, onClose }: {
  transactionId: string
  photo: Attachment | null
  canDelete: boolean
  onClose: () => void
}) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [confirming, setConfirming] = useState(false)
  const close = () => {
    setConfirming(false)
    onClose()
  }
  const remove = useMutation({
    mutationFn: (id: string) => transactionsApi.attachments.delete(transactionId, id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['attachments', transactionId] })
      queryClient.invalidateQueries({ queryKey: ['transactions'] })
      toast.success(t('transactions.attachmentDeleted'))
      close()
    },
    onError: (error) => toast.error(errorFromResponse(t, error)),
  })
  const url = useFileUrl(transactionId, photo?.id)
  return (
    <Dialog open={!!photo} onOpenChange={(open) => !open && !remove.isPending && close()}>
      <DialogContent className="flex max-h-[calc(100dvh-2rem)] flex-col sm:max-w-3xl">
        <DialogHeader>
          <DialogTitle className="pe-8 text-base break-all">{photo?.filename}</DialogTitle>
          <DialogDescription className="sr-only">{t('purchaseItems.photos')}</DialogDescription>
        </DialogHeader>
        <div className="min-h-0 flex-1 overflow-auto">
          {!url ? (
            <Loader2 className="mx-auto my-12 animate-spin text-muted-foreground" aria-label={t('common.loading')} />
          ) : photo?.content_type === 'application/pdf' ? (
            <iframe src={url} title={photo.filename} className="h-[75dvh] w-full rounded-md border" />
          ) : (
            <img src={url} alt={photo?.filename ?? ''} className="w-full" />
          )}
        </div>
        {canDelete && photo && (
          <div className="flex flex-wrap items-center justify-end gap-2">
            {confirming ? (
              <>
                <span role="status" className="me-auto text-sm max-sm:basis-full">{t('transactions.attachmentDeleteConfirm')}</span>
                <Button type="button" variant="outline" className="h-11 sm:h-9" disabled={remove.isPending} onClick={() => setConfirming(false)}>
                  {t('common.cancel')}
                </Button>
                <Button type="button" variant="destructive" className="h-11 sm:h-9" disabled={remove.isPending} onClick={() => remove.mutate(photo.id)}>
                  {remove.isPending && <Loader2 className="animate-spin" />}
                  {t('common.delete')}
                </Button>
              </>
            ) : (
              <Button type="button" variant="outline" className="h-11 sm:h-9" onClick={() => setConfirming(true)}>
                <Trash2 />
                {t('common.delete')}
              </Button>
            )}
          </div>
        )}
      </DialogContent>
    </Dialog>
  )
}

export function PurchaseReceiptPhotos({ transactionId, lastRead, reading, starting, canWrite, onRead }: {
  transactionId: string
  /** The photos of the last read, in the order it took them. */
  lastRead: string[] | null
  reading: boolean
  starting: boolean
  canWrite: boolean
  onRead: (attachmentIds: string[]) => void
}) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const input = useRef<HTMLInputElement>(null)
  // The photos to read, in order. Null until something is changed by hand.
  const [picked, setPicked] = useState<string[] | null>(null)
  const [viewing, setViewing] = useState<Attachment | null>(null)
  const queryKey = ['attachments', transactionId]
  const { data: attachments = [] } = useQuery({
    queryKey,
    queryFn: () => transactionsApi.attachments.list(transactionId),
  })
  const { data: limits } = useQuery({
    queryKey: ['settings', 'attachments'],
    queryFn: () => settingsApi.attachments(),
    staleTime: 5 * 60 * 1000,
  })

  const photos = attachments.filter((file) => PHOTO_TYPES.includes(file.content_type))
  const known = new Set(photos.map((photo) => photo.id))
  const chosen = (picked ?? lastRead ?? photos.map((photo) => photo.id).slice(0, MAX_PHOTOS)).filter((id) => known.has(id))
  const ordered = [
    ...chosen.map((id) => photos.find((photo) => photo.id === id) as Attachment),
    ...photos.filter((photo) => !chosen.includes(photo.id)),
  ]

  const upload = useMutation({
    mutationFn: async (files: File[]) => {
      const added: string[] = []
      let room = (limits?.max_attachments_per_transaction ?? 10) - attachments.length
      for (const file of files) {
        if (!PHOTO_TYPES.includes(file.type)) {
          toast.error(t('documentAi.errors.unsupported_file'))
        } else if (file.size > (limits?.max_file_size_mb ?? 10) * 1024 * 1024) {
          toast.error(t('transactions.attachmentTooLarge'))
        } else if (room < 1) {
          toast.error(t('transactions.attachmentMaxReached'))
          break
        } else {
          // One at a time, so they are listed in the order they were chosen.
          try {
            added.push((await transactionsApi.attachments.upload(transactionId, file)).id)
            room -= 1
          } catch (error) {
            toast.error(errorFromResponse(t, error))
          }
        }
      }
      return added
    },
    onSuccess: async (added) => {
      if (!added.length) return
      await queryClient.invalidateQueries({ queryKey })
      setPicked([...chosen, ...added].slice(0, MAX_PHOTOS))
      queryClient.invalidateQueries({ queryKey: ['transactions'] })
    },
  })

  const move = (id: string, by: -1 | 1) => {
    const next = [...chosen]
    const from = next.indexOf(id)
    next.splice(from, 1)
    next.splice(from + by, 0, id)
    setPicked(next)
  }
  const locked = !canWrite || reading || starting || upload.isPending

  return (
    <section aria-label={t('purchaseItems.photos')} className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-medium">{t('purchaseItems.photos')}</h3>
        {canWrite && (
          <div className="flex flex-wrap gap-2">
            <input
              ref={input}
              type="file"
              multiple
              accept={PHOTO_TYPES.join(',')}
              className="hidden"
              aria-label={t('purchaseItems.addPhotos')}
              onChange={(event) => {
                const files = Array.from(event.target.files ?? [])
                event.target.value = ''
                if (files.length) upload.mutate(files)
              }}
            />
            <Button type="button" variant="outline" className="h-11 sm:h-9" disabled={locked} onClick={() => input.current?.click()}>
              {upload.isPending ? <Loader2 className="animate-spin" /> : <ImagePlus />}
              {t('purchaseItems.addPhotos')}
            </Button>
            <Button type="button" className="h-11 sm:h-9" disabled={locked || !chosen.length} onClick={() => onRead(chosen)}>
              {reading || starting ? <Loader2 className="animate-spin" /> : <ScanLine />}
              {reading || starting ? t('purchaseItems.reading') : t('purchaseItems.read')}
            </Button>
          </div>
        )}
      </div>
      {canWrite && <p className="text-xs text-muted-foreground">{t('purchaseItems.photosHint')}</p>}
      {ordered.length > 0 && (
        <ul className="flex gap-2 overflow-x-auto pb-1">
          {ordered.map((photo) => {
            const place = chosen.indexOf(photo.id)
            const included = place >= 0
            return (
              <li key={photo.id} className="w-24 shrink-0 rounded-lg border bg-card">
                <button
                  type="button"
                  aria-label={t('purchaseItems.openPhoto', { name: photo.filename })}
                  onClick={() => setViewing(photo)}
                  className={`flex h-24 w-full items-center justify-center overflow-hidden rounded-t-lg bg-muted/50 transition-opacity hover:opacity-80 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/50 ${included ? '' : 'opacity-40'}`}
                >
                  <Thumbnail transactionId={transactionId} photo={photo} />
                </button>
                {canWrite && (
                  <div className="flex items-center justify-between">
                    <Hint label={t('purchaseItems.moveEarlier')}>
                      <button type="button" className={ICON_BUTTON} disabled={locked || place < 1}
                        aria-label={t('purchaseItems.moveEarlier')} onClick={() => move(photo.id, -1)}>
                        <ChevronLeft size={16} className="rtl:rotate-180" />
                      </button>
                    </Hint>
                    <label className="flex h-11 items-center gap-1 text-xs tabular-nums sm:h-8">
                      <input
                        type="checkbox"
                        className="h-4 w-4 accent-primary"
                        checked={included}
                        disabled={locked || (!included && chosen.length >= MAX_PHOTOS)}
                        aria-label={t('purchaseItems.includePhoto', { name: photo.filename })}
                        onChange={() => setPicked(included ? chosen.filter((id) => id !== photo.id) : [...chosen, photo.id])}
                      />
                      {included ? place + 1 : ''}
                    </label>
                    <Hint label={t('purchaseItems.moveLater')}>
                      <button type="button" className={ICON_BUTTON} disabled={locked || !included || place === chosen.length - 1}
                        aria-label={t('purchaseItems.moveLater')} onClick={() => move(photo.id, 1)}>
                        <ChevronRight size={16} className="rtl:rotate-180" />
                      </button>
                    </Hint>
                  </div>
                )}
              </li>
            )
          })}
        </ul>
      )}
      <PhotoView transactionId={transactionId} photo={viewing} canDelete={!locked} onClose={() => setViewing(null)} />
    </section>
  )
}
