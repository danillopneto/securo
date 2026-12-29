// The product as it will be searched (ADR F0046): a search is only made from
// what the person confirmed here.
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Camera, Loader2, Search } from 'lucide-react'
import { toast } from 'sonner'

import { PriceCheckPhoto } from '@/components/price-check-photo'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { useDisplayLocale } from '@/hooks/use-display-locale'
import { formatAmountInput, parseAmountInput } from '@/lib/format'
import type { CompareRequest, Product } from '@/lib/price-check'
import { cn } from '@/lib/utils'

const FIELDS = [['name', 120], ['brand', 80], ['line', 80], ['size', 40]] as const

export function PriceCheckConfirm({ product, storePrice, photoUrl, busy, onCompare, onAnotherPhoto }: {
  product: Product
  storePrice: string | null
  /** Undefined while the photo is on its way: its place is held. */
  photoUrl: string | null | undefined
  busy: boolean
  onCompare: (product: CompareRequest) => void
  onAnotherPhoto: () => void
}) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const [draft, setDraft] = useState(() => ({
    name: product.name ?? '', brand: product.brand ?? '', line: product.line ?? '', size: product.size ?? '',
  }))
  const [price, setPrice] = useState(() => (storePrice ? formatAmountInput(Number(storePrice), locale, 2, 2) : ''))

  const submit = () => {
    const amount = price.trim() ? parseAmountInput(price, locale) : null
    if (price.trim() && (amount === null || amount <= 0 || amount >= 1e9)) {
      toast.error(t('priceCheck.invalidPrice'))
      return
    }
    onCompare({
      name: draft.name.trim(), brand: draft.brand.trim() || null, line: draft.line.trim() || null,
      size: draft.size.trim() || null, store_price: amount === null ? null : amount.toFixed(2),
    })
  }

  return (
    <form
      aria-labelledby="price-check-confirm"
      className="max-w-2xl space-y-4 rounded-xl border bg-card p-4"
      onSubmit={(event) => {
        event.preventDefault()
        if (draft.name.trim().length > 1 && !busy) submit()
      }}
    >
      {photoUrl === undefined && <div aria-hidden="true" className="h-56 w-full rounded-lg bg-muted" />}
      {photoUrl && <PriceCheckPhoto url={photoUrl} className="h-56 w-full" imageClassName="object-contain" />}
      <div className="space-y-1">
        <h2 id="price-check-confirm" className="text-sm font-medium">{t('priceCheck.confirmTitle')}</h2>
        <p className="text-sm text-muted-foreground">{t('priceCheck.confirmHint')}</p>
      </div>
      <div className="grid grid-cols-2 gap-3">
        {FIELDS.map(([field, limit]) => (
          // On a phone a label may take two lines: the boxes of a row stay level.
          <div key={field} className={cn('flex flex-col justify-end gap-2', field === 'name' && 'col-span-2')}>
            <Label htmlFor={`price-check-${field}`}>{t(`priceCheck.fields.${field}`)}</Label>
            <Input id={`price-check-${field}`} className="h-11 sm:h-9" maxLength={limit} value={draft[field]}
              required={field === 'name'} disabled={busy}
              onChange={(event) => setDraft({ ...draft, [field]: event.target.value })} />
          </div>
        ))}
        <div className="flex flex-col justify-end gap-2">
          <Label htmlFor="price-check-price">{t('priceCheck.fields.storePrice')}</Label>
          <Input id="price-check-price" className="h-11 sm:h-9" inputMode="decimal" maxLength={16} value={price}
            disabled={busy} onChange={(event) => setPrice(event.target.value)} />
        </div>
      </div>
      <p className="text-xs text-muted-foreground">{t('priceCheck.storePriceHint')}</p>
      <div className="flex flex-col gap-2 sm:flex-row">
        <Button type="submit" className="h-11 sm:h-9" disabled={busy || draft.name.trim().length < 2}>
          {busy ? <Loader2 className="animate-spin" /> : <Search />}{t('priceCheck.title')}
        </Button>
        {photoUrl !== null && (
          <Button type="button" variant="outline" className="h-11 sm:h-9" disabled={busy} onClick={onAnotherPhoto}>
            <Camera />{t('priceCheck.anotherPhoto')}
          </Button>
        )}
      </div>
      <p className="text-xs text-muted-foreground">
        {t('priceCheck.spends')}
      </p>
    </form>
  )
}
