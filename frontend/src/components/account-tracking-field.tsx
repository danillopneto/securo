import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'

import { Label } from '@/components/ui/label'
import { Switch } from '@/components/ui/switch'
import { accounts as accountsApi } from '@/lib/api'
import { invalidateFinancialQueries } from '@/lib/invalidate-queries'
import type { Account } from '@/types'

/**
 * "Only track" for the signed-in member (ADR F0001): the account stays listed
 * with its balance, but leaves their balance, net worth, reports and
 * transaction list. Personal, so the other members still count it.
 *
 * Saved at once, like the logo, since it is not part of the account itself.
 */
export function AccountTrackingField({ account }: { account: Account }) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [trackingOnly, setTrackingOnly] = useState(!!account.tracking_only)
  const [error, setError] = useState<string | null>(null)

  const mutation = useMutation({
    mutationFn: (on: boolean) => accountsApi.setViewPreference(account.id, on ? 'tracking_only' : null),
    onSuccess: (saved) => {
      setError(null)
      setTrackingOnly(saved.tracking_only)
      // Every total the person sees changes with it.
      invalidateFinancialQueries(queryClient)
    },
    onError: () => setError(t('accounts.trackingOnlyFailed')),
  })

  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between gap-3">
        <Label id={`tracking-only-${account.id}`}>{t('accounts.trackingOnly')}</Label>
        <Switch
          checked={trackingOnly}
          disabled={mutation.isPending}
          onCheckedChange={(on) => mutation.mutate(on)}
          aria-labelledby={`tracking-only-${account.id}`}
        />
      </div>
      <p className={error ? 'text-xs text-destructive' : 'text-xs text-muted-foreground'} role={error ? 'alert' : undefined}>
        {error ?? t('accounts.trackingOnlyHint')}
      </p>
    </div>
  )
}
