import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'

import { useDisplayLocaleSettled } from '@/hooks/use-display-locale'

/**
 * Mounts a form that writes and reads numbers in the display format only once
 * the instance's number format has loaded. A form's drafts are written when it
 * mounts: before the format lands they would be in the fallback one, and the
 * setting arriving later would read "1,234.56" under "1.234,56". Upstream's
 * own forms hold their fields disabled and rewrite the drafts instead; these
 * start from saved values, so waiting to mount is the whole fix.
 */
export function WhenLocaleSettled({ children }: { children: ReactNode }) {
  const { t } = useTranslation()
  const settled = useDisplayLocaleSettled()
  if (settled) return <>{children}</>
  return (
    <p role="status" className="py-6 text-center text-sm text-muted-foreground">
      {t('common.loading')}
    </p>
  )
}
