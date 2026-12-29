import { useEffect } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'

import { useAuth } from '@/contexts/auth-context'

const TOAST_ID = 'slow-loading'
/** Long enough that a healthy connection never shows it. */
export const SLOW_AFTER = 4000

/**
 * Says that the app is still waiting when something on screen has been
 * loading for a while, whichever page it is on: a stalled connection leaves
 * only grey blocks otherwise. Data being refreshed does not count, and neither
 * does a screen that already says what it waits for (`LoadingNotice`).
 */
export function SlowLoadingNotice() {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const { isLoading: signingIn } = useAuth()

  useEffect(() => {
    let since = new Map<string, number>()
    let shown = false
    const check = () => {
      const now = Date.now()
      const waiting = queryClient.getQueryCache().getAll()
        .filter((query) => query.state.status === 'pending' && query.state.fetchStatus !== 'idle' && query.getObserversCount() > 0)
        .map((query) => query.queryHash)
      if (signingIn) waiting.push('session')
      since = new Map(waiting.map((key) => [key, since.get(key) ?? now]))
      const slow = [...since.values()].some((start) => now - start >= SLOW_AFTER)
        && !document.querySelector('[data-loading-notice]')
      if (slow === shown) return
      shown = slow
      if (slow) toast.loading(t('common.loadingSlow'), { id: TOAST_ID, duration: Infinity })
      else toast.dismiss(TOAST_ID)
    }
    const timer = setInterval(check, 500)
    return () => {
      clearInterval(timer)
      if (shown) toast.dismiss(TOAST_ID)
    }
  }, [queryClient, signingIn, t])

  return null
}
