import { Pencil } from 'lucide-react'
import { useTranslation } from 'react-i18next'

import { Hint } from '@/components/ui/tooltip'

/** Next to an average price the person typed, rather than one worked out from trades (ADR F0010). */
export function EnteredPriceMark() {
  const { t } = useTranslation()
  const label = t('assets.avgPriceEntered')
  return (
    <Hint label={label}>
      <span
        role="img"
        tabIndex={0}
        aria-label={label}
        className="ms-1 inline-flex rounded-sm align-middle text-muted-foreground transition-colors hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
      >
        <Pencil size={10} aria-hidden="true" />
      </span>
    </Hint>
  )
}
