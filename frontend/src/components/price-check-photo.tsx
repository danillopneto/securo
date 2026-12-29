// The product's photo in a price check (ADR F0046): it opens large, and a click
// or tap on a point brings it closer, to read a price tag.
import { useLayoutEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'

import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { cn } from '@/lib/utils'

const CLOSER = 2.5

function LargePhoto({ url }: { url: string }) {
  const { t } = useTranslation()
  const room = useRef<HTMLDivElement>(null)
  const image = useRef<HTMLImageElement>(null)
  /** The width it takes up close, and the point asked for, from 0 to 1. */
  const [close, setClose] = useState<{ width: number; x: number; y: number } | null>(null)

  useLayoutEffect(() => {
    if (!close || !room.current || !image.current) return
    room.current.scrollLeft = close.x * image.current.offsetWidth - room.current.clientWidth / 2
    room.current.scrollTop = close.y * image.current.offsetHeight - room.current.clientHeight / 2
  }, [close])

  const toggle = (event: React.MouseEvent) => {
    if (close || !image.current) return setClose(null)
    const box = image.current.getBoundingClientRect()
    // A keyboard's click has no point: the middle.
    const at = (point: number, start: number, size: number) => (event.detail && size ? (point - start) / size : 0.5)
    setClose({ width: box.width * CLOSER, x: at(event.clientX, box.left, box.width), y: at(event.clientY, box.top, box.height) })
  }

  return (
    // Left to right in every language, so that scrolling starts at the left. The height
    // stays the same up close, and the dialog doesn't move.
    <div ref={room} dir="ltr" className="flex h-[70dvh] overflow-auto rounded-lg bg-muted">
      <button type="button" aria-label={t('priceCheck.zoom')} aria-pressed={!!close} onClick={toggle}
        className={cn('m-auto shrink-0 rounded-lg focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none focus-visible:ring-inset',
          close ? 'cursor-zoom-out' : 'max-w-full cursor-zoom-in')}>
        <img ref={image} src={url} alt={t('priceCheck.photoAlt')} style={close ? { width: close.width } : undefined}
          className={cn('block', close ? 'max-w-none' : 'max-h-[70dvh] max-w-full')} />
      </button>
    </div>
  )
}

export function PriceCheckPhoto({ url, className, imageClassName }: { url: string; className?: string; imageClassName: string }) {
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)
  return (
    <>
      <button type="button" aria-label={`${t('common.view')}: ${t('priceCheck.photoAlt')}`} onClick={() => setOpen(true)}
        className={cn('block cursor-zoom-in overflow-hidden rounded-lg bg-muted transition-opacity hover:opacity-80 focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none', className)}>
        <img src={url} alt={t('priceCheck.photoAlt')} className={cn('size-full', imageClassName)} />
      </button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="sm:max-w-3xl">
          <DialogHeader>
            <DialogTitle className="pe-8 text-base">{t('priceCheck.photoAlt')}</DialogTitle>
            <DialogDescription>{t('priceCheck.zoomHint')}</DialogDescription>
          </DialogHeader>
          <LargePhoto url={url} />
        </DialogContent>
      </Dialog>
    </>
  )
}
