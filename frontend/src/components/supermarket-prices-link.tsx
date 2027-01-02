import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { ChevronRight, ShoppingBasket } from 'lucide-react'

import { useFeatureFlags } from '@/hooks/use-feature-flags'

/** The way from the admin settings to the supermarket prices' own page (ADR F0072). */
export function SupermarketPricesLink() {
  const { t } = useTranslation()
  const { supermarketPricesEnabled } = useFeatureFlags()
  if (!supermarketPricesEnabled) return null
  return (
    <Link
      to="/admin/supermarket-prices"
      className="mb-8 flex items-center gap-3 rounded-xl border border-border/60 bg-card px-5 py-4 transition-colors hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
    >
      <ShoppingBasket size={15} className="shrink-0 text-muted-foreground" aria-hidden="true" />
      <span className="min-w-0 flex-1">
        <span className="block text-sm font-semibold text-foreground">{t('supermarketAdmin.title')}</span>
        <span className="block text-xs text-muted-foreground">{t('supermarketAdmin.about')}</span>
      </span>
      <ChevronRight size={16} className="shrink-0 text-muted-foreground rtl:rotate-180" aria-hidden="true" />
    </Link>
  )
}
