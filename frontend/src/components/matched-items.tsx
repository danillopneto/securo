import { ShoppingBasket } from 'lucide-react'
import { useTranslation } from 'react-i18next'

import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { formatCurrency } from '@/lib/format'
import type { Transaction } from '@/types'

/**
 * The items of the purchase a search found this row by, with their prices:
 * without them nothing in the row says why it is there (ADR F0035).
 */
export function MatchedItems({ tx, locale }: {
  tx: Pick<Transaction, 'matched_items' | 'matched_item_count'>
  locale: string
}) {
  const { t } = useTranslation()
  const { mask } = usePrivacyMode()
  const items = tx.matched_items ?? []
  if (!items.length) return null
  const more = (tx.matched_item_count ?? items.length) - items.length
  return (
    <ul aria-label={t('purchaseItems.title')} className="mt-0.5 space-y-0.5 text-xs text-muted-foreground">
      {items.map((item, index) => (
        <li key={index} className="flex items-start gap-1">
          <ShoppingBasket size={12} className="mt-0.5 shrink-0" aria-hidden="true" />
          <span className="min-w-0 break-words">
            <span className="text-foreground">{item.description}</span>
            {item.amount != null && (
              <span className="tabular-nums"> · {mask(formatCurrency(Number(item.amount), item.currency, locale))}</span>
            )}
          </span>
        </li>
      ))}
      {more > 0 && <li className="ps-4">{t('plugins.andMore', { count: more })}</li>}
    </ul>
  )
}
