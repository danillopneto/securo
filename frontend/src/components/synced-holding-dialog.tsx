import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import { DatePickerInput } from '@/components/ui/date-picker-input'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { WhenLocaleSettled } from '@/components/when-locale-settled'
import { useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { assets } from '@/lib/api'
import { extractApiError } from '@/lib/api-errors'
import { getAssetLabel } from '@/lib/asset-label'
import { assetTypeKey, canEnterAveragePrice, syncedTypeOptions } from '@/lib/asset-types'
import { canHaveMaturity, isCreditBond } from '@/lib/fixed-income'
import { readAmount, unreadableAmount } from '@/lib/amount-bounds'
import { formatAmountInput, formatCurrency } from '@/lib/format'
import type { Asset } from '@/types'

// An average price keeps up to six decimals, as the holding's price does, and is above zero.
const PRICE = { places: 6, above: 0 }

/**
 * What the person can correct on a holding a bank connection keeps
 * (ADR F0010): its type, and the average price when the provider sends no
 * purchase history; a fixed-income holding's maturity (ADR F0015); who owes a
 * CRI, CRA or debenture (ADR F0016). Everything else stays the connection's.
 */
export function SyncedHoldingDialog({ asset, onClose }: { asset: Asset | null; onClose: () => void }) {
  return (
    <Dialog open={!!asset} onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="sm:max-w-md">
        {asset && (
          <WhenLocaleSettled>
            <SyncedHoldingForm key={asset.id} asset={asset} onClose={onClose} />
          </WhenLocaleSettled>
        )}
      </DialogContent>
    </Dialog>
  )
}

function SyncedHoldingForm({ asset, onClose }: { asset: Asset; onClose: () => void }) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const { mask } = usePrivacyMode()
  const queryClient = useQueryClient()
  const priceEditable = canEnterAveragePrice(asset)
  const initialPrice = asset.average_price != null ? formatAmountInput(asset.average_price, locale, 6, 2) : ''
  const [type, setType] = useState(asset.type)
  const [priceText, setPriceText] = useState(initialPrice)
  const [maturity, setMaturity] = useState(asset.maturity_date ?? '')
  const [debtor, setDebtor] = useState(asset.entered_debtor ?? '')

  const price = readAmount(priceText, locale, PRICE)
  const invalid = priceEditable && unreadableAmount(priceText, locale, PRICE)
  const typeChanged = type !== asset.type
  const priceChanged = priceEditable && priceText.trim() !== initialPrice
  // Picked from the type on screen: switching to fixed income offers it at once.
  const maturityEditable = canHaveMaturity(type) && asset.valuation_method !== 'market_price'
  const maturityChanged = maturityEditable && maturity !== (asset.maturity_date ?? '')
  const debtorEditable = isCreditBond(asset.fixed_income_terms)
  const debtorChanged = debtorEditable && debtor.trim() !== (asset.entered_debtor ?? '')
  const changed = typeChanged || priceChanged || maturityChanged || debtorChanged

  const mutation = useMutation({
    mutationFn: () => assets.update(asset.id, {
      ...(typeChanged ? { type } : {}),
      ...(priceChanged ? { entered_average_price: price } : {}),
      ...(maturityChanged ? { maturity_date: maturity || null } : {}),
      ...(debtorChanged ? { entered_debtor: debtor.trim() || null } : {}),
    }),
    onSuccess: () => {
      for (const key of ['assets', 'stock-market', 'portfolio-trend', 'dashboard', 'asset-performance']) {
        void queryClient.invalidateQueries({ queryKey: [key] })
      }
      toast.success(t('assets.updated'))
      onClose()
    },
    onError: (error) => toast.error(extractApiError(error, t('common.error'))),
  })

  return (
    <>
      <DialogHeader>
        <DialogTitle>{t('assets.syncedEditTitle', { name: getAssetLabel(asset).primary })}</DialogTitle>
        <DialogDescription>{t('assets.syncedEditHint')}</DialogDescription>
      </DialogHeader>
      <form
        className="min-w-0 space-y-4"
        onSubmit={(event) => {
          event.preventDefault()
          if (!invalid && changed) mutation.mutate()
        }}
      >
        <div className="space-y-2">
          <Label htmlFor="synced-holding-type">{t('assets.type')}</Label>
          <Select value={type} onValueChange={setType}>
            <SelectTrigger id="synced-holding-type" className="w-full"><SelectValue /></SelectTrigger>
            <SelectContent>
              {syncedTypeOptions(asset).map((option) => (
                <SelectItem key={option} value={option}>{t(assetTypeKey(option))}</SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        {asset.valuation_method === 'market_price' && !asset.is_sold && (
          <div className="space-y-2">
            <Label htmlFor="synced-holding-price">{t('assets.colAvgPrice')} ({asset.currency})</Label>
            <Input
              id="synced-holding-price"
              inputMode="decimal"
              autoComplete="off"
              value={priceText}
              disabled={!priceEditable}
              aria-invalid={invalid || undefined}
              aria-describedby="synced-holding-price-note"
              onChange={(event) => setPriceText(event.target.value)}
            />
            {/* The total catches a misplaced decimal separator before it is saved. */}
            <p id="synced-holding-price-note" aria-live="polite" className="min-h-8 text-xs text-muted-foreground">
              {!priceEditable
                ? t('assets.avgPriceFromTrades')
                : invalid
                  ? <span className="text-rose-700 dark:text-rose-400">{t('assets.avgPriceInvalid')}</span>
                  : price != null
                    ? t('assets.avgPriceInvested', { amount: mask(formatCurrency(price * (asset.units ?? 0), asset.currency, locale)) })
                    : t('assets.avgPriceHint')}
            </p>
          </div>
        )}
        {maturityEditable && (
          <div className="space-y-2">
            <Label htmlFor="synced-holding-maturity">{t('assets.maturityDate')}</Label>
            <DatePickerInput
              id="synced-holding-maturity"
              value={maturity}
              onChange={setMaturity}
              clearable
            />
            <p className="text-xs text-muted-foreground">{t('assets.maturitySyncNote')}</p>
          </div>
        )}
        {debtorEditable && (
          <div className="space-y-2">
            <Label htmlFor="synced-holding-debtor">{t('assets.termsDebtor')}</Label>
            <Input
              id="synced-holding-debtor"
              autoComplete="off"
              maxLength={255}
              value={debtor}
              aria-describedby="synced-holding-debtor-note"
              onChange={(event) => setDebtor(event.target.value)}
            />
            <p id="synced-holding-debtor-note" className="text-xs text-muted-foreground">{t('assets.debtorNote')}</p>
          </div>
        )}
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onClose}>{t('common.cancel')}</Button>
          <Button type="submit" disabled={invalid || mutation.isPending || !changed}>
            {mutation.isPending ? t('common.loading') : t('common.save')}
          </Button>
        </DialogFooter>
      </form>
    </>
  )
}
