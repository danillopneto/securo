import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'

import { Label } from '@/components/ui/label'
import { Switch } from '@/components/ui/switch'
import { accounts as accountsApi } from '@/lib/api'
import { invalidateSyncedRecords } from '@/lib/invalidate-queries'
import type { Account } from '@/types'

/**
 * Count this account's reserved balances (cofrinhos) as investments
 * (ADR F0002). On, each reserve becomes an asset in a wallet named after the
 * account and reaches net worth; off, the reserves are only shown here
 * (ADR 0022). A workspace setting, so only a writer can change it.
 *
 * Saved at once, like "only track", since it is not part of the account form.
 */
export function AccountReservesInvestmentsField({
  account,
  canWrite,
}: {
  account: Account
  canWrite: boolean
}) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [enabled, setEnabled] = useState(!!account.reserves_as_investments)
  const [error, setError] = useState<string | null>(null)

  const mutation = useMutation({
    mutationFn: (on: boolean) => accountsApi.setReservesAsInvestments(account.id, on),
    onSuccess: (saved) => {
      setError(null)
      setEnabled(saved.reserves_as_investments)
      // Net worth and the assets both change with it.
      invalidateSyncedRecords(queryClient)
    },
    onError: () => setError(t('accounts.reservesAsInvestmentsFailed')),
  })

  const labelId = `reserves-as-investments-${account.id}`
  return (
    <div className="space-y-1 mt-3 pt-3 border-t border-border">
      <div className="flex items-center justify-between gap-3">
        <Label id={labelId}>{t('accounts.reservesAsInvestments')}</Label>
        <Switch
          checked={enabled}
          disabled={!canWrite || mutation.isPending}
          onCheckedChange={(on) => mutation.mutate(on)}
          aria-labelledby={labelId}
        />
      </div>
      <p
        className={error ? 'text-xs text-destructive' : 'text-xs text-muted-foreground'}
        role={error ? 'alert' : undefined}
      >
        {error ?? t('accounts.reservesAsInvestmentsHint')}
      </p>
    </div>
  )
}
