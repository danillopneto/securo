import { useTranslation } from 'react-i18next'
import { cn } from '@/lib/utils'
import type { AccountCard, Transaction } from '@/types'

/**
 * Which card of the account made a purchase: "Ana · Ending 0223", or only the
 * ending when the card has no label. Renders nothing for a row without a card.
 * Endings repeat across accounts, so a label is matched within the row's own.
 */
export function TransactionCardLabel({
  tx,
  cards,
  className,
}: {
  tx: Pick<Transaction, 'account_id' | 'card_masked_number'>
  cards: AccountCard[]
  className?: string
}) {
  const { t } = useTranslation()
  if (!tx.card_masked_number) return null

  const label = cards.find(
    (card) => card.account_id === tx.account_id && card.masked_number === tx.card_masked_number,
  )?.label
  const ending = t('accounts.cardEnding', { number: tx.card_masked_number })
  return (
    <span className={cn('block truncate text-xs text-muted-foreground tabular-nums', className)}>
      {label ? `${label} · ${ending}` : ending}
    </span>
  )
}
