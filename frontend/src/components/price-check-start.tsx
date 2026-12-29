// Starting a price check (ADR F0046): a photo of the product, or its name.
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Camera, ImagePlus, Loader2 } from 'lucide-react'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { PRODUCT_PHOTO_TYPES } from '@/lib/price-check'

export function PriceCheckStart({ sending, searchesLeft, onPhoto, onTyped, onChangeKey }: {
  sending: boolean
  searchesLeft: number | null
  onPhoto: (photo: File) => void
  onTyped: (name: string) => void
  onChangeKey: () => void
}) {
  const { t } = useTranslation()
  const picker = useRef<HTMLInputElement>(null)
  const camera = useRef<HTMLInputElement>(null)
  const [name, setName] = useState('')

  const pick = (input: HTMLInputElement) => {
    const photo = input.files?.[0]
    input.value = ''
    if (!photo) return
    if (PRODUCT_PHOTO_TYPES.includes(photo.type)) onPhoto(photo)
    else toast.error(t('priceCheck.errors.not_a_photo'))
  }

  return (
    <section aria-label={t('priceCheck.title')} className="space-y-4 rounded-xl border bg-card p-4">
      <p className="text-sm text-muted-foreground">{t('priceCheck.hint')}</p>
      <input ref={camera} type="file" className="hidden" accept="image/*" capture="environment"
        aria-label={t('documentAi.receipt.takePhoto')} onChange={(event) => pick(event.target)} />
      <input ref={picker} type="file" className="hidden" accept={PRODUCT_PHOTO_TYPES.join(',')}
        aria-label={t('priceCheck.choosePhoto')} onChange={(event) => pick(event.target)} />
      <div className="flex flex-wrap gap-2">
        {/* A computer has no camera for `capture`: it would open the same file picker. */}
        <Button className="h-11 flex-1 pointer-fine:hidden sm:h-9 sm:flex-none" disabled={sending} onClick={() => camera.current?.click()}>
          {sending ? <Loader2 className="animate-spin" /> : <Camera />}{t('documentAi.receipt.takePhoto')}
        </Button>
        <Button variant="outline" className="h-11 flex-1 sm:h-9 sm:flex-none" disabled={sending} onClick={() => picker.current?.click()}>
          {/* Without the camera's button, this one shows that the photo is on its way. */}
          {sending ? <><Loader2 className="hidden animate-spin pointer-fine:block" /><ImagePlus className="pointer-fine:hidden" /></> : <ImagePlus />}
          {t('priceCheck.choosePhoto')}
        </Button>
      </div>
      <form
        className="space-y-2"
        onSubmit={(event) => {
          event.preventDefault()
          if (name.trim().length > 1) onTyped(name.trim())
        }}
      >
        <Label htmlFor="price-check-name">{t('priceCheck.typeLabel')}</Label>
        <div className="flex flex-col gap-2 sm:flex-row">
          <Input id="price-check-name" className="h-11 sm:h-9 sm:min-w-0 sm:flex-1" maxLength={120} value={name}
            placeholder={t('priceCheck.typePlaceholder')} onChange={(event) => setName(event.target.value)} />
          <Button type="submit" variant="outline" className="h-11 sm:h-9" disabled={sending || name.trim().length < 2}>
            {t('priceCheck.continue')}
          </Button>
        </div>
      </form>
      <div className="flex flex-wrap items-center justify-between gap-x-3">
        <p className="text-xs text-muted-foreground tabular-nums">
          {searchesLeft !== null && t('priceCheck.searchesLeft', { number: searchesLeft })}
        </p>
        <Button variant="link" className="h-11 px-0 text-xs text-accent-foreground sm:h-8" onClick={onChangeKey}>
          {t('priceCheck.changeKey')}
        </Button>
      </div>
    </section>
  )
}
