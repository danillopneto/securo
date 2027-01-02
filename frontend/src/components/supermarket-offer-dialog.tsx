// Correcting what was read on a flyer before it becomes a price (ADR F0072).
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ExternalLink } from 'lucide-react'

import { FormDialogBody, FormDialogContent, FormField } from '@/components/form-dialog'
import { Button } from '@/components/ui/button'
import { Dialog, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { useDisplayLocale } from '@/hooks/use-display-locale'
import { formatAmountInput, parseAmountInput } from '@/lib/format'
import type { OfferAnswer, OfferQuestion, PriceUnit } from '@/lib/supermarket-admin'

export function SupermarketOfferDialog({ offer, busy, onSave, onClose }: {
  offer: OfferQuestion
  busy: boolean
  onSave: (answer: OfferAnswer) => void
  onClose: () => void
}) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const [name, setName] = useState(offer.name)
  const [price, setPrice] = useState(() => formatAmountInput(Number(offer.price), locale, 2, 2))
  const [unit, setUnit] = useState<PriceUnit>(offer.unit)
  const [tried, setTried] = useState(false)
  const amount = parseAmountInput(price, locale)
  const badPrice = amount === null || amount < 0.01 || amount >= 1e9
  const badName = !name.trim()

  return (
    <Dialog open onOpenChange={(open) => { if (!open) onClose() }}>
      <FormDialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{t('supermarketAdmin.correctTitle')}</DialogTitle>
          <DialogDescription>{offer.supermarket}</DialogDescription>
        </DialogHeader>
        <form
          className="flex min-h-0 flex-1 flex-col gap-4"
          onSubmit={(event) => {
            event.preventDefault()
            setTried(true)
            if (badName || badPrice || busy) return
            onSave({ use: true, name: name.trim(), price: amount.toFixed(2), unit })
          }}
        >
          <FormDialogBody>
            <FormField id="offer-name" label={t('priceCheck.fields.name')} error={tried && badName ? t('supermarketAdmin.nameMissing') : undefined} hint="">
              <Input
                id="offer-name" value={name} maxLength={200} aria-invalid={tried && badName}
                aria-describedby="offer-name-note" onChange={(event) => setName(event.target.value)}
              />
            </FormField>
            <div className="grid grid-cols-[minmax(0,1fr)_minmax(0,1fr)] gap-3">
              <FormField id="offer-price" label={t('purchaseItems.amount')} error={tried && badPrice ? t('priceCheck.invalidPrice') : undefined} hint="">
                <Input
                  id="offer-price" value={price} inputMode="decimal" aria-invalid={tried && badPrice}
                  aria-describedby="offer-price-note" onChange={(event) => setPrice(event.target.value)}
                />
              </FormField>
              <FormField id="offer-unit" label={t('purchaseItems.unit')}>
                <Select value={unit} onValueChange={(value) => setUnit(value as PriceUnit)}>
                  <SelectTrigger id="offer-unit" className="w-full"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value="UN">{t('supermarketAdmin.perUnit')}</SelectItem>
                    <SelectItem value="KG">{t('supermarketAdmin.perKilo')}</SelectItem>
                  </SelectContent>
                </Select>
              </FormField>
            </div>
            <FlyerLink url={offer.flyer_url} />
          </FormDialogBody>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>{t('common.cancel')}</Button>
            <Button type="submit" disabled={busy}>{t('common.save')}</Button>
          </DialogFooter>
        </form>
      </FormDialogContent>
    </Dialog>
  )
}

export function FlyerLink({ url }: { url: string }) {
  const { t } = useTranslation()
  return (
    <a
      href={url} target="_blank" rel="noopener noreferrer"
      className="inline-flex min-h-11 items-center gap-1.5 rounded-sm text-sm font-medium text-primary hover:underline focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none sm:min-h-0"
    >
      {t('supermarketAdmin.openFlyer')}<ExternalLink size={14} aria-hidden="true" />
    </a>
  )
}
