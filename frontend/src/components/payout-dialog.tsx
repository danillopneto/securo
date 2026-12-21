import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'

import { CurrencySelect } from '@/components/currency-select'
import { PayoutAssetSelect } from '@/components/payout-asset-select'
import { Button } from '@/components/ui/button'
import { DatePickerInput } from '@/components/ui/date-picker-input'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { WhenLocaleSettled } from '@/components/when-locale-settled'
import { useDisplayLocale } from '@/hooks/use-display-locale'
import { assets as assetsApi } from '@/lib/api'
import { extractApiError } from '@/lib/api-errors'
import { localDateString } from '@/lib/date-utils'
import { readAmount, unreadableAmount } from '@/lib/amount-bounds'
import { formatAmountInput } from '@/lib/format'
import { PAYOUT_KINDS, savePayout, type Payout, type PayoutKind, type PayoutPerson } from '@/lib/payouts'

interface PayoutDialogProps {
  /** A payout to change, or 'new'. */
  payout: Payout | 'new' | null
  people: PayoutPerson[]
  currentUserId: string
  primaryCurrency: string
  onClose: () => void
}

/** Type a payout in, or change one typed before. */
export function PayoutDialog({ payout, ...props }: PayoutDialogProps) {
  return (
    <Dialog open={!!payout} onOpenChange={(open) => !open && props.onClose()}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-md">
        {payout && (
          <WhenLocaleSettled>
            <PayoutForm key={payout === 'new' ? 'new' : payout.id} payout={payout === 'new' ? null : payout} {...props} />
          </WhenLocaleSettled>
        )}
      </DialogContent>
    </Dialog>
  )
}

function PayoutForm({ payout, people, currentUserId, primaryCurrency, onClose }: Omit<PayoutDialogProps, 'payout'> & {
  payout: Payout | null
}) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const queryClient = useQueryClient()
  // Sold and archived ones too: a payout can come after the sale.
  const { data: assets = [] } = useQuery({
    queryKey: ['assets', 'payout-options'],
    queryFn: () => assetsApi.list(true),
  })
  const [assetId, setAssetId] = useState(payout?.asset_id ?? null)
  const [code, setCode] = useState(payout?.code ?? '')
  const [userId, setUserId] = useState(payout?.user_id ?? currentUserId)
  const [kind, setKind] = useState<PayoutKind>(payout?.kind ?? 'dividend')
  const [date, setDate] = useState(payout?.date ?? localDateString())
  const [amountText, setAmountText] = useState(payout ? formatAmountInput(Number(payout.amount), locale, 2, 2) : '')
  const [currency, setCurrency] = useState(payout?.currency ?? primaryCurrency)
  const [notes, setNotes] = useState(payout?.notes ?? '')

  // Two decimals, as Numeric(15, 2) keeps, and never zero.
  const amount = readAmount(amountText, locale, { places: 2, min: 0.01 })
  const amountInvalid = unreadableAmount(amountText, locale, { places: 2, min: 0.01 })
  const ready = !!(assetId || code) && amount != null && !amountInvalid && !!date

  const mutation = useMutation({
    mutationFn: () => savePayout(payout?.id ?? null, {
      asset_id: assetId,
      code: assetId ? null : code,
      user_id: userId,
      date,
      kind,
      amount: amount ?? 0,
      // Not asked here; kept as it was on a payout that has one.
      tax: Number(payout?.tax ?? 0),
      currency,
      notes: notes.trim() || null,
    }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['payouts'] })
      toast.success(t('payouts.saved'))
      onClose()
    },
    onError: (error) => toast.error(extractApiError(error, t('common.error'))),
  })

  return (
    <>
      <DialogHeader>
        <DialogTitle>{payout ? t('payouts.editTitle') : t('payouts.add')}</DialogTitle>
        <DialogDescription>{t('payouts.formHint')}</DialogDescription>
      </DialogHeader>
      <form
        className="min-w-0 space-y-4"
        onSubmit={(event) => {
          event.preventDefault()
          if (ready) mutation.mutate()
        }}
      >
        <div className="space-y-2">
          <Label htmlFor="payout-asset">{t('assets.colAsset')}</Label>
          <PayoutAssetSelect
            id="payout-asset"
            assets={assets}
            ownerOf={(asset) => people.length > 1
              ? people.find((person) => person.user_id === asset.user_id)?.name ?? null
              : null}
            value={assetId}
            code={code}
            onAsset={(asset) => {
              setAssetId(asset.id)
              setCurrency(asset.currency)
              if (people.some((person) => person.user_id === asset.user_id)) setUserId(asset.user_id)
            }}
            onCode={(typed) => { setAssetId(null); setCode(typed) }}
          />
        </div>
        {people.length > 1 && (
          <div className="space-y-2">
            <Label htmlFor="payout-person">{t('payouts.person')}</Label>
            <Select value={userId} onValueChange={setUserId}>
              <SelectTrigger id="payout-person" className="w-full"><SelectValue /></SelectTrigger>
              <SelectContent>
                {people.map((person) => (
                  <SelectItem key={person.user_id} value={person.user_id}>{person.name}</SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        )}
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-2">
            <Label htmlFor="payout-kind">{t('payouts.kind')}</Label>
            <Select value={kind} onValueChange={(value) => setKind(value as PayoutKind)}>
              <SelectTrigger id="payout-kind" className="w-full"><SelectValue /></SelectTrigger>
              <SelectContent>
                {PAYOUT_KINDS.map((option) => (
                  <SelectItem key={option} value={option}>{t(`payouts.kinds.${option}`)}</SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="space-y-2">
            <Label id="payout-date-label" htmlFor="payout-date">{t('transactions.date')}</Label>
            <DatePickerInput id="payout-date" labelledBy="payout-date-label" value={date} onChange={setDate} className="w-full" />
          </div>
          <div className="space-y-2">
            <Label htmlFor="payout-amount">{t('payouts.received')}</Label>
            <Input
              id="payout-amount"
              inputMode="decimal"
              autoComplete="off"
              value={amountText}
              aria-invalid={amountInvalid || undefined}
              aria-describedby="payout-amount-note"
              onChange={(event) => setAmountText(event.target.value)}
            />
          </div>
          <div className="space-y-2">
            <Label htmlFor="payout-currency">{t('assets.currency')}</Label>
            <CurrencySelect id="payout-currency" value={currency} onChange={setCurrency} compact />
          </div>
        </div>
        <p id="payout-amount-note" aria-live="polite" className="min-h-4 text-xs text-muted-foreground">
          {amountInvalid ? (
            <span className="text-rose-700 dark:text-rose-400">
              {t('common.invalidAmount', { example: formatAmountInput(1234.5, locale, 2, 2) })}
            </span>
          ) : t('payouts.receivedHint')}
        </p>
        <div className="space-y-2">
          <Label htmlFor="payout-notes">{t('transactions.notes')}</Label>
          <Input id="payout-notes" maxLength={500} value={notes} onChange={(event) => setNotes(event.target.value)} />
        </div>
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onClose}>{t('common.cancel')}</Button>
          <Button type="submit" disabled={!ready || mutation.isPending}>
            {mutation.isPending ? t('common.loading') : t('common.save')}
          </Button>
        </DialogFooter>
      </form>
    </>
  )
}
