import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { AlertCircle, Check, Loader2 } from 'lucide-react'
import { toast } from 'sonner'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { DeleteConfirmationDialog } from '@/components/delete-confirmation-dialog'
import { providerCredentials, type MyProviderCredentialStatus } from '@/lib/api'

const QUERY_KEY = ['provider-credentials', 'mine']

// What the API answers when it refuses credentials, and the text each gets.
const KNOWN_ERRORS: Record<string, (provider: string) => string> = {
  provider_account_change: (provider) => `providerCredentials.${provider}.clientChanged`,
  // Checked with the provider before saving (ADR F0003).
  provider_credentials_rejected: (provider) => `providerCredentials.${provider}.rejected`,
  provider_unreachable: () => 'providerCredentials.unreachable',
}

// Do not retain Axios errors containing the credential request body.
function credentialError(error: unknown) {
  const detail = (error as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
  return new Error(typeof detail === 'string' && Object.hasOwn(KNOWN_ERRORS, detail) ? detail : 'failed')
}

function errorText(error: Error, provider: string) {
  const known = Object.hasOwn(KNOWN_ERRORS, error.message) ? KNOWN_ERRORS[error.message] : undefined
  return known ? known(provider) : 'common.error'
}

function ProviderCredentialsForm({
  status,
  onDone,
}: {
  status: MyProviderCredentialStatus
  onDone: () => void
}) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const provider = status.name
  const [values, setValues] = useState<Record<string, string>>(() =>
    Object.fromEntries(status.fields.map((field) => [field, ''])),
  )
  const save = useMutation({
    gcTime: 0,
    mutationFn: async () => {
      try {
        await providerCredentials.set(provider, values)
      } catch (error) {
        throw credentialError(error)
      }
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: QUERY_KEY })
      // The connection picker answers as the person connecting sees it.
      void queryClient.invalidateQueries({ queryKey: ['connections', 'providers'] })
      toast.success(t('providerCredentials.saved'))
      onDone()
    },
    onError: (error: Error) => toast.error(t(errorText(error, provider))),
  })
  const canSave = status.fields.every((field) => values[field].trim()) && !save.isPending

  return (
    <form
      aria-label={t(`providerCredentials.${provider}.name`)}
      className="space-y-3 pt-1"
      onSubmit={(event) => {
        event.preventDefault()
        if (canSave) save.mutate()
      }}
    >
      {status.fields.map((field) => (
        <div key={field} className="space-y-2">
          <Label htmlFor={`my-${field}`}>{t(`providerSettings.fields.${field}`)}</Label>
          <Input
            id={`my-${field}`}
            type="password"
            autoComplete="new-password"
            spellCheck={false}
            disabled={save.isPending}
            value={values[field]}
            onChange={(event) => setValues((current) => ({ ...current, [field]: event.target.value }))}
          />
        </div>
      ))}
      <div className="flex justify-end gap-2">
        <Button type="button" variant="outline" disabled={save.isPending} onClick={onDone}>
          {t('common.cancel')}
        </Button>
        <Button type="submit" disabled={!canSave}>
          {save.isPending && <Loader2 className="size-4 animate-spin motion-reduce:animate-none" aria-hidden="true" />}
          {t(`providerSettings.catalog.${save.isPending ? 'saving' : 'saveChanges'}`)}
        </Button>
      </div>
    </form>
  )
}

/**
 * The signed-in person's own bank provider clients (ADR F0003). The bank
 * connections they make, in any workspace, live under these, so two people
 * sharing a workspace can each keep their banks in their own account.
 */
export function MyProviderCredentialsDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [editing, setEditing] = useState<string | null>(null)
  const [removing, setRemoving] = useState<string | null>(null)
  const { data, isError, isPending, refetch } = useQuery({
    queryKey: QUERY_KEY,
    // Read only once opened: the dialog is mounted with every page.
    queryFn: () => providerCredentials.mine(),
    enabled: open,
  })

  const remove = useMutation({
    mutationFn: async (provider: string) => {
      try {
        await providerCredentials.remove(provider)
      } catch (error) {
        throw credentialError(error)
      }
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: QUERY_KEY })
      void queryClient.invalidateQueries({ queryKey: ['connections', 'providers'] })
      toast.success(t('providerCredentials.removed'))
    },
    onError: (error: Error, provider: string) => toast.error(t(errorText(error, provider))),
    onSettled: () => setRemoving(null),
  })

  const close = () => {
    setEditing(null)
    onClose()
  }

  return (
    <>
      <Dialog open={open} onOpenChange={(next) => { if (!next) close() }}>
        <DialogContent className="sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>{t('providerCredentials.title')}</DialogTitle>
            <DialogDescription>{t('providerCredentials.description')}</DialogDescription>
          </DialogHeader>
          {isError ? (
            <div role="alert" className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-destructive/20 bg-destructive/5 p-3">
              <p className="flex items-center gap-2 text-sm text-destructive">
                <AlertCircle className="size-4" aria-hidden="true" />
                {t('common.error')}
              </p>
              <Button type="button" variant="outline" className="h-8 shadow-none" onClick={() => void refetch()}>
                {t('common.retry')}
              </Button>
            </div>
          ) : isPending ? (
            <Loader2 className="size-4 animate-spin text-muted-foreground motion-reduce:animate-none" aria-label={t('common.loading')} />
          ) : (
            <ul className="divide-y divide-border/40 rounded-lg border border-border/60">
              {data.map((status) => {
                const text = (key: string, options?: Record<string, unknown>) =>
                  t(`providerCredentials.${status.name}.${key}`, options)
                return (
                  <li key={status.name} className="space-y-3 px-3 py-3">
                    <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
                      <div className="min-w-0 flex-1 basis-48">
                        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                          <p className="text-sm font-medium text-foreground">{text('name')}</p>
                          {status.invalid ? (
                            <Badge variant="outline" className="border-destructive/20 bg-destructive/5 text-destructive">
                              <AlertCircle aria-hidden="true" />
                              {t('providerCredentials.invalid')}
                            </Badge>
                          ) : status.has_credentials ? (
                            <Badge variant="outline" className="border-primary/15 bg-primary/5 text-primary">
                              <Check aria-hidden="true" />
                              {t('providerCredentials.own')}
                            </Badge>
                          ) : (
                            <Badge variant="outline" className="text-muted-foreground">{t('providerCredentials.notSet')}</Badge>
                          )}
                        </div>
                        <p className="mt-1 text-xs leading-relaxed text-muted-foreground">{text('description')}</p>
                        <p className="mt-1 text-xs text-muted-foreground">
                          {t('providerCredentials.connections', { count: status.connections })}
                        </p>
                      </div>
                      {editing !== status.name && (
                        <div className="flex items-center gap-1.5">
                          {status.has_credentials && (
                            <Button
                              type="button"
                              variant="ghost"
                              className="h-8 shadow-none"
                              aria-label={`${t('providerCredentials.remove')}: ${text('name')}`}
                              onClick={() => setRemoving(status.name)}
                            >
                              {t('providerCredentials.remove')}
                            </Button>
                          )}
                          <Button
                            type="button"
                            variant="outline"
                            className="h-8 shadow-none"
                            disabled={!status.can_store_secrets}
                            aria-label={`${t(status.has_credentials ? 'providerCredentials.replace' : 'providerCredentials.set')}: ${text('name')}`}
                            onClick={() => setEditing(status.name)}
                          >
                            {t(status.has_credentials ? 'providerCredentials.replace' : 'providerCredentials.set')}
                          </Button>
                        </div>
                      )}
                    </div>
                    {!status.can_store_secrets && (
                      <p className="text-xs text-muted-foreground">{t('providerCredentials.cannotStore')}</p>
                    )}
                    {editing === status.name && (
                      <ProviderCredentialsForm status={status} onDone={() => setEditing(null)} />
                    )}
                  </li>
                )
              })}
            </ul>
          )}
        </DialogContent>
      </Dialog>
      {removing && (
        <DeleteConfirmationDialog
          open
          title={t(`providerCredentials.${removing}.removeTitle`)}
          description={t(`providerCredentials.${removing}.removeDescription`)}
          isPending={remove.isPending}
          confirmLabel={t('providerCredentials.remove')}
          onClose={() => setRemoving(null)}
          onConfirm={() => remove.mutate(removing)}
        />
      )}
    </>
  )
}
