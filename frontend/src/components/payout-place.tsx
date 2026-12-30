// Imported payouts whose units match no trade (ADR F0061): of the holding here,
// or of units kept apart. The history has them either way.
import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Check, X } from 'lucide-react'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import { useDateLocale, useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { extractApiError } from '@/lib/api-errors'
import { formatCurrency } from '@/lib/format'
import { invalidatePayoutQueries, placePayout, type Payout } from '@/lib/payouts'

const FIRST_SHOWN = 5

export function PayoutPlace({ waiting, personName, canWrite }: {
  waiting: Payout[]
  /** Null when there is only one person. */
  personName: ((id: string) => string) | null
  canWrite: boolean
}) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const dateLocale = useDateLocale()
  const { mask } = usePrivacyMode()
  const queryClient = useQueryClient()
  const [all, setAll] = useState(false)

  const answer = useMutation({
    mutationFn: ({ payout, inHolding }: { payout: Payout; inHolding: boolean }) => placePayout(payout.id, inHolding),
    onSuccess: () => {
      invalidatePayoutQueries(queryClient)
      toast.success(t('payouts.saved'))
    },
    onError: (error) => toast.error(extractApiError(error, t('common.error'))),
  })

  if (waiting.length === 0) return null
  const day = (value: string) => new Date(`${value}T00:00:00`).toLocaleDateString(dateLocale)
  const shown = all ? waiting : waiting.slice(0, FIRST_SHOWN)

  return (
    <section aria-labelledby="payouts-place" className="mb-4 overflow-hidden rounded-xl border border-border bg-card shadow-sm">
      <div className="border-b border-border px-4 py-3">
        <h2 id="payouts-place" className="text-sm font-semibold">{t('payouts.placeTitle', { total: waiting.length })}</h2>
        <p className="mt-1 text-xs text-muted-foreground">{t('payouts.placeHint')}</p>
      </div>
      <ul className="divide-y divide-border">
        {shown.map((item) => (
          <li key={item.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3 text-sm">
            <div className="min-w-0 flex-1 basis-60">
              <p className="flex flex-wrap items-baseline gap-x-2">
                <span className="font-medium">{item.code}</span>
                <span className="font-medium tabular-nums">{mask(formatCurrency(Number(item.amount), item.currency, locale))}</span>
              </p>
              <p className="text-xs text-muted-foreground">
                {[day(item.date), t(`payouts.kinds.${item.kind}`), personName?.(item.user_id)].filter(Boolean).join(' · ')}
              </p>
              <p className="mt-1 text-xs">
                {t('payouts.placeFact', {
                  institution: item.institution ?? '—',
                  quantity: mask(Number(item.quantity).toLocaleString(locale, { maximumFractionDigits: 8 })),
                })}
              </p>
            </div>
            {canWrite && (
              <div className="flex flex-wrap gap-2">
                <Button
                  variant="outline" size="sm" disabled={answer.isPending}
                  aria-label={`${t('payouts.placeNo')}: ${item.code}, ${day(item.date)}`}
                  onClick={() => answer.mutate({ payout: item, inHolding: false })}
                >
                  <X size={14} aria-hidden="true" />{t('payouts.placeNo')}
                </Button>
                <Button
                  size="sm" disabled={answer.isPending}
                  aria-label={`${t('payouts.placeYes')}: ${item.code}, ${day(item.date)}`}
                  onClick={() => answer.mutate({ payout: item, inHolding: true })}
                >
                  <Check size={14} aria-hidden="true" />{t('payouts.placeYes')}
                </Button>
              </div>
            )}
          </li>
        ))}
      </ul>
      {shown.length < waiting.length && (
        <div className="border-t border-border p-2 text-center">
          <Button variant="ghost" size="sm" onClick={() => setAll(true)}>
            {t('common.showMore', { count: waiting.length - shown.length })}
          </Button>
        </div>
      )}
    </section>
  )
}
