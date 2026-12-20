import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { BellRing } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import {
  askPermission,
  currentSubscription,
  disablePush,
  enablePush,
  pushApi,
  pushState,
  readEnvironment,
  type PushState,
} from '@/lib/web-push'

/**
 * Turning Web Push on for this device (ADR F0018). Shown only where the
 * instance has push on; which kinds reach the device is the "Phone" switch
 * of each kind below it.
 */
export function PushDeviceCard() {
  const { t, i18n } = useTranslation()
  const queryClient = useQueryClient()
  const { data: publicKey } = useQuery({ queryKey: ['push', 'key'], queryFn: pushApi.key, staleTime: Infinity })
  const { data: devices } = useQuery({ queryKey: ['push', 'devices'], queryFn: pushApi.devices, enabled: !!publicKey })
  const { data: subscription } = useQuery({
    queryKey: ['push', 'subscription'],
    queryFn: currentSubscription,
    enabled: !!publicKey,
  })

  const refresh = async () => {
    await queryClient.invalidateQueries({ queryKey: ['push'] })
    // The phone switch appears or goes with the device.
    await queryClient.invalidateQueries({ queryKey: ['notification-preferences'] })
  }
  const enable = useMutation({
    mutationFn: (asked: Promise<NotificationPermission>) => enablePush(publicKey as string, i18n.language, asked),
    onSuccess: async (state) => {
      await refresh()
      if (state === 'denied') toast.error(t('notifications.push.denied'))
    },
    onError: () => toast.error(t('notifications.push.enableFailed')),
  })
  const disable = useMutation({
    mutationFn: () => disablePush(devices ?? []),
    onSettled: refresh,
  })
  const test = useMutation({
    mutationFn: pushApi.test,
    onSuccess: () => toast.success(t('notifications.push.testSent')),
    onError: () => toast.error(t('notifications.push.testFailed')),
  })

  if (!publicKey) return null
  const registered = !!subscription && (devices ?? []).some((device) => device.endpoint === subscription.endpoint)
  const state: PushState = pushState(readEnvironment(), registered)
  const busy = enable.isPending || disable.isPending

  return (
    <section
      aria-labelledby="push-device-title"
      className="flex flex-col gap-3 rounded-xl border border-border bg-card px-4 py-4 sm:flex-row sm:items-center"
    >
      <span
        aria-hidden
        className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-muted text-muted-foreground"
      >
        <BellRing size={16} />
      </span>
      <div className="min-w-0 flex-1">
        <h2 id="push-device-title" className="text-sm font-medium">
          {t('notifications.push.title')}
        </h2>
        <p className="text-xs text-muted-foreground">
          {state === 'on' && t('notifications.push.enabled')}
          {state === 'off' && t('notifications.push.hint')}
          {state === 'install' && t('notifications.push.install')}
          {state === 'denied' && t('notifications.push.denied')}
          {state === 'unsupported' && t('notifications.push.unsupported')}
        </p>
      </div>
      {state === 'off' && (
        <Button size="sm" onClick={() => enable.mutate(askPermission())} disabled={busy}>
          {t('notifications.push.enable')}
        </Button>
      )}
      {state === 'on' && (
        <div className="flex flex-wrap gap-2">
          <Button size="sm" variant="outline" onClick={() => test.mutate()} disabled={test.isPending}>
            {t('notifications.push.test')}
          </Button>
          <Button size="sm" variant="outline" onClick={() => disable.mutate()} disabled={busy}>
            {t('notifications.push.disable')}
          </Button>
        </div>
      )}
    </section>
  )
}
