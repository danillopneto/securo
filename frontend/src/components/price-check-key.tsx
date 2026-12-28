// The person's own SerpApi key (ADR F0046): added before the first check, and
// changed or removed later. It is never shown again.
import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Trans, useTranslation } from 'react-i18next'
import { Loader2 } from 'lucide-react'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { priceCheckApi, priceCheckError, SEARCH_KEY_KEY, SEARCH_USAGE_KEY, type KeyStatus } from '@/lib/price-check'

function SiteLink({ children }: { children?: React.ReactNode }) {
  return (
    <a href="https://serpapi.com" target="_blank" rel="noopener noreferrer" className="text-accent-foreground underline underline-offset-2">
      {children}
    </a>
  )
}

export function PriceCheckKey({ status, onDone }: { status: KeyStatus; onDone?: () => void }) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [key, setKey] = useState('')
  const change = useMutation({
    // The key does not stay in the cache.
    gcTime: 0,
    mutationFn: (action: 'save' | 'remove') =>
      action === 'save' ? priceCheckApi.saveKey(key.trim()) : priceCheckApi.removeKey(),
    onSuccess: async (_, action) => {
      setKey('')
      toast.success(t(action === 'save' ? 'priceCheck.key.saved' : 'priceCheck.key.removed'))
      queryClient.removeQueries({ queryKey: [SEARCH_USAGE_KEY] })
      await queryClient.invalidateQueries({ queryKey: [SEARCH_KEY_KEY] })
      onDone?.()
    },
    onError: (error) => toast.error(priceCheckError(t, error)),
  })
  const blocked = !status.can_store_secrets

  return (
    <section aria-labelledby="price-check-key" className="space-y-4 rounded-xl border bg-card p-4">
      <h2 id="price-check-key" className="text-sm font-medium">{t('priceCheck.key.title')}</h2>
      <p className="text-sm text-muted-foreground">{t('priceCheck.key.intro')}</p>
      <ol className="list-decimal space-y-1 ps-5 text-sm">
        <li>
          <Trans
            i18nKey="priceCheck.key.step1"
            components={{ site: <SiteLink /> }}
          />
        </li>
        <li>{t('priceCheck.key.step2')}</li>
        <li>{t('priceCheck.key.step3')}</li>
      </ol>
      {(status.invalid || blocked) && (
        <p role="alert" className="text-sm text-destructive">
          {t(blocked ? 'providerCredentials.cannotStore' : 'priceCheck.key.invalid')}
        </p>
      )}
      <form
        className="space-y-3"
        onSubmit={(event) => {
          event.preventDefault()
          if (key.trim() && !change.isPending) change.mutate('save')
        }}
      >
        <div className="space-y-2">
          <Label htmlFor="serpapi-key">{t('priceCheck.key.label')}</Label>
          <Input
            id="serpapi-key" type="password" autoComplete="new-password" spellCheck={false} maxLength={200}
            className="h-11 sm:h-9" value={key} disabled={change.isPending || blocked}
            onChange={(event) => setKey(event.target.value)}
          />
        </div>
        <div className="flex flex-wrap gap-2">
          <Button type="submit" className="h-11 sm:h-9" disabled={!key.trim() || change.isPending || blocked}>
            {change.isPending && <Loader2 className="animate-spin" />}{t('priceCheck.key.save')}
          </Button>
          {onDone && (
            <Button type="button" variant="outline" className="h-11 sm:h-9" disabled={change.isPending} onClick={onDone}>
              {t('common.cancel')}
            </Button>
          )}
          {status.has_key && (
            <Button type="button" variant="ghost" className="h-11 sm:h-9" disabled={change.isPending} onClick={() => change.mutate('remove')}>
              {t('priceCheck.key.remove')}
            </Button>
          )}
        </div>
      </form>
      <p className="text-xs text-muted-foreground">{t('priceCheck.key.privacy')}</p>
    </section>
  )
}
