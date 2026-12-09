import { useRef, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Trash2 } from 'lucide-react'

import { AccountIcon } from '@/components/account-icon'
import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'
import { accounts as accountsApi } from '@/lib/api'
import type { Account } from '@/types'

/** Same limit as the API's (account_logo_service.MAX_UPLOAD_BYTES), checked
 *  here first so a large photo is refused before it is sent. */
const MAX_UPLOAD_BYTES = 5 * 1024 * 1024

/**
 * An account's own logo: uploaded, shown instead of the institution's, and
 * removable to bring the institution's (or the account type's icon) back.
 *
 * Saved at once, not with the rest of the form, like the invoice logo: the
 * file goes up as soon as it is picked.
 */
export function AccountLogoField({ account }: { account: Account }) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const fileInput = useRef<HTMLInputElement>(null)
  // The dialog's `account` is the row it was opened with; each change
  // answers with the account as it now is, which this follows.
  const [logoId, setLogoId] = useState(account.logo_id ?? null)
  const [error, setError] = useState<string | null>(null)

  const onSaved = (saved: Account) => {
    setError(null)
    setLogoId(saved.logo_id ?? null)
    void queryClient.invalidateQueries({ queryKey: ['accounts'] })
  }

  const uploadMutation = useMutation({
    mutationFn: (file: File) => accountsApi.uploadLogo(account.id, file),
    onSuccess: onSaved,
    onError: () => setError(t('accounts.logoFailed')),
  })
  const removeMutation = useMutation({
    mutationFn: () => accountsApi.removeLogo(account.id),
    onSuccess: onSaved,
    onError: () => setError(t('accounts.logoRemoveFailed')),
  })
  const busy = uploadMutation.isPending || removeMutation.isPending

  return (
    <div className="space-y-2">
      <Label>{t('accounts.logo')}</Label>
      <div className="flex items-center gap-3">
        <AccountIcon account={{ ...account, logo_id: logoId }} size="lg" />
        <Button
          type="button"
          size="sm"
          variant="outline"
          disabled={busy}
          onClick={() => fileInput.current?.click()}
        >
          {logoId ? t('accounts.logoReplace') : t('accounts.logoUpload')}
        </Button>
        {logoId && (
          <Button
            type="button"
            size="sm"
            variant="ghost"
            disabled={busy}
            onClick={() => removeMutation.mutate()}
            aria-label={t('accounts.logoRemove')}
          >
            <Trash2 className="h-4 w-4" />
          </Button>
        )}
        <input
          ref={fileInput}
          type="file"
          accept="image/png,image/jpeg,image/webp,image/gif"
          className="hidden"
          data-testid="account-logo-input"
          onChange={(event) => {
            const file = event.target.files?.[0]
            event.target.value = ''
            if (!file) return
            if (file.size > MAX_UPLOAD_BYTES) {
              setError(t('accounts.logoFailed'))
              return
            }
            uploadMutation.mutate(file)
          }}
        />
      </div>
      <p className={error ? 'text-xs text-destructive' : 'text-xs text-muted-foreground'} role={error ? 'alert' : undefined}>
        {error ?? t('accounts.logoHint')}
      </p>
    </div>
  )
}
