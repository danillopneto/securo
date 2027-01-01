// The purchases a category's month owed back sums, under its line on the bills
// page (ADR F0030). Those linked to a recurring item are listed apart, struck
// through: that item is its own bill.
import { Link } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { Check } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { useDateLocale, useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { moneyContext, partInstallment, transactionLink, type Bill } from '@/lib/bills'
import { formatCurrency, ltrAmount } from '@/lib/format'

export function BillCategoryParts({ bill, id, onReceive }: {
  bill: Bill
  /** The list's id, named by the toggle's `aria-controls`. */
  id: string
  /** Offered while the month is still owed and the person may write. */
  onReceive?: () => void
}) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const dateLocale = useDateLocale()
  const { mask } = usePrivacyMode()
  const day = (iso: string) =>
    new Date(`${iso}T12:00:00`).toLocaleDateString(dateLocale, { day: '2-digit', month: 'short' })
  const parts = bill.parts ?? []
  return (
    <div id={id} className="mt-2 rounded-lg border bg-muted/40 p-2">
      <ul className="space-y-1 max-sm:space-y-0 max-sm:divide-y" aria-label={t('bills.category.partsOf', { name: bill.description })}>
        {parts.map((part) => {
          const installment = partInstallment(part)
          const out = !!part.left_out
          return (
            <li key={part.transaction_id} className="text-xs max-sm:py-1">
              {/* On a phone the name takes its own line, and a tap anywhere on
                  the purchase opens it. */}
              <div className="relative flex flex-wrap items-center gap-x-2 gap-y-1 max-sm:min-h-11 max-sm:content-center sm:flex-nowrap">
                <span className="shrink-0 tabular-nums text-muted-foreground sm:w-12">{day(part.date)}</span>
                <Link
                  to={transactionLink(part)}
                  className={`order-first min-w-0 basis-full truncate underline-offset-4 hover:underline max-sm:text-sm max-sm:after:absolute max-sm:after:inset-0 sm:order-none sm:flex-1 ${
                    out ? 'text-muted-foreground line-through' : 'text-foreground'
                  }`}
                >
                  {part.description}
                </Link>
                {installment && (
                  <span className="shrink-0 rounded-full border px-1.5 py-px text-[10px] font-medium tabular-nums text-muted-foreground">
                    <span className="sr-only">{t('bills.installment.badge')} </span>
                    {installment}
                  </span>
                )}
                {part.pending && (
                  <span className="shrink-0 text-[10px] text-muted-foreground">{t('bills.category.pending')}</span>
                )}
                <span className={`ms-auto shrink-0 tabular-nums max-sm:text-sm ${out ? 'text-muted-foreground line-through' : ''}`}>
                  {mask(ltrAmount(formatCurrency(Number(part.amount), bill.currency, locale)))}
                </span>
              </div>
              {out && (
                <p className="text-[11px] sm:ms-14 text-muted-foreground">
                  {part.left_out_name
                    ? t('bills.category.leftOut', { name: part.left_out_name })
                    : t('bills.category.leftOutUnnamed')}
                </p>
              )}
            </li>
          )
        })}
      </ul>
      {onReceive && (
        <div className="mt-2 flex justify-end">
          <Button type="button" size="sm" variant="outline" className="max-sm:h-11 max-sm:w-full" onClick={onReceive}>
            <Check size={14} aria-hidden="true" />{t('bills.markPaid', moneyContext(bill.direction))}
          </Button>
        </div>
      )}
    </div>
  )
}
