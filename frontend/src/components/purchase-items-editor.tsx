// The lines of a purchase and its totals (ADR F0035), for the transaction's
// screen and for a receipt still in the queue (ADR F0039).
import { useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { AlertTriangle, Check, Pencil, Plus, Trash2 } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import type { AmountNotation } from '@/hooks/use-amount-reader'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { formatAmountInput, formatCurrency, formatUnits } from '@/lib/format'
import {
  checkOf, emptyItem, formatUnitPrice, itemErrors, totalErrors, withAmount,
  type Draft, type DraftItem, type ItemField, type TotalField,
} from '@/lib/purchase-items'

const GOOD = 'text-emerald-700 dark:text-emerald-400'
const WARN = 'text-amber-700 dark:text-amber-400'
const ROW =
  'flex min-h-11 w-full items-center gap-3 rounded-md px-2 py-2 text-start transition-colors enabled:hover:bg-accent ' +
  'enabled:hover:text-accent-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/50'

/** Says a line opens for editing; gone when it does not. */
function EditMark({ disabled }: { disabled: boolean }) {
  return disabled ? null : <Pencil size={14} className="shrink-0 text-muted-foreground" aria-hidden="true" data-testid="edit-mark" />
}

export function PurchaseItemsEditor({ draft, notation, locked, canWrite, empty, open, onOpen, onChange }: {
  draft: Draft
  notation: AmountNotation
  /** Nothing opens for editing: a viewer, or something is under way. */
  locked: boolean
  canWrite: boolean
  /** What to say when there are no items. */
  empty: string | null
  /** The key of the line being edited. */
  open: string | null
  onOpen: (key: string | null) => void
  onChange: (draft: Draft) => void
}) {
  const { t } = useTranslation()
  const setItem = (item: DraftItem) =>
    onChange({ ...draft, items: draft.items.map((old) => (old.key === item.key ? item : old)) })
  const addItem = () => {
    const item = emptyItem()
    onChange({ ...draft, items: [...draft.items, item] })
    onOpen(item.key)
  }

  return (
    <>
      <section aria-label={t('purchaseItems.items')} className="space-y-1">
        <h3 className="text-sm font-medium">
          {t('purchaseItems.items')}{draft.items.length > 0 && ` (${draft.items.length})`}
        </h3>
        {draft.items.length === 0 && empty && (
          <p className="py-4 text-sm text-muted-foreground">{empty}</p>
        )}
        <ul className="-mx-2 divide-y">
          {draft.items.map((item) => (
            <li key={item.key} className="py-0.5">
              {open === item.key && !locked ? (
                <ItemFields
                  item={item}
                  notation={notation}
                  onChange={setItem}
                  onDone={() => onOpen(null)}
                  onRemove={() => {
                    onOpen(null)
                    onChange({ ...draft, items: draft.items.filter((old) => old.key !== item.key) })
                  }}
                />
              ) : (
                <ItemRow item={item} currency={draft.currency} notation={notation} disabled={locked} onOpen={() => onOpen(item.key)} />
              )}
            </li>
          ))}
        </ul>
        {canWrite && (
          <Button type="button" variant="outline" className="h-11 sm:h-9" disabled={locked} onClick={addItem}>
            <Plus />{t('purchaseItems.addItem')}
          </Button>
        )}
      </section>

      {(draft.items.length > 0 || draft.total) && (
        <Totals draft={draft} notation={notation} disabled={locked} onChange={onChange} />
      )}
    </>
  )
}

function ItemRow({ item, currency, notation, disabled, onOpen }: {
  item: DraftItem
  currency: string
  notation: AmountNotation
  disabled: boolean
  onOpen: () => void
}) {
  const { t } = useTranslation()
  const { mask } = usePrivacyMode()
  const quantity = notation.read(item.quantity)
  const unitPrice = notation.read(item.unitPrice)
  const amount = notation.read(item.amount)
  const wrong = itemErrors(item, notation.read).length > 0
  // One unit at the line's own price says nothing the line does not.
  const each = quantity === 1 && unitPrice === amount ? '' : [
    quantity !== null ? `${formatUnits(quantity, notation.locale)}${item.unit ? ` ${item.unit}` : ''}` : '',
    unitPrice !== null ? mask(formatUnitPrice(unitPrice, currency, notation.locale)) : '',
  ].filter(Boolean).join(' × ')
  return (
    <button type="button" disabled={disabled} onClick={onOpen} className={ROW}>
      <span className="min-w-0 flex-1">
        <span className="flex items-baseline justify-between gap-3">
          <span className="min-w-0 text-sm break-words">{item.description || t('purchaseItems.noDescription')}</span>
          <span className={`shrink-0 text-sm tabular-nums ${amount === null ? 'text-muted-foreground' : 'font-medium'}`}>
            {amount === null ? t('purchaseItems.noPrice') : mask(formatCurrency(amount, currency, notation.locale))}
          </span>
      </span>
      {each && <span className="block text-xs text-muted-foreground tabular-nums">{each}</span>}
      {wrong && <span className="block text-xs text-destructive">{t('purchaseItems.fixLine')}</span>}
      </span>
      <EditMark disabled={disabled} />
    </button>
  )
}

function ItemFields({ item, notation, onChange, onDone, onRemove }: {
  item: DraftItem
  notation: AmountNotation
  onChange: (item: DraftItem) => void
  onDone: () => void
  onRemove: () => void
}) {
  const { t } = useTranslation()
  const id = useId()
  const wrong = itemErrors(item, notation.read)
  const field = (name: ItemField | 'unit', label: string, className: string, limit: number, set: (value: string) => DraftItem) => (
    <div className={`space-y-1 ${className}`}>
      <Label htmlFor={`${id}-${name}`} className="text-xs">{label}</Label>
      <Input
        id={`${id}-${name}`}
        className="h-11 sm:h-9"
        value={item[name]}
        maxLength={limit}
        autoComplete="off"
        autoFocus={name === 'description'}
        inputMode={name === 'description' || name === 'unit' ? undefined : 'decimal'}
        aria-invalid={(name !== 'unit' && wrong.includes(name)) || undefined}
        onChange={(event) => onChange(set(event.target.value))}
        onKeyDown={(event) => { if (event.key === 'Enter') { event.preventDefault(); onDone() } }}
      />
    </div>
  )
  return (
    <div className="space-y-3 rounded-md border bg-card p-3">
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        {field('description', t('purchaseItems.description'), 'col-span-2 sm:col-span-4', 200, (description) => ({ ...item, description }))}
        {field('quantity', t('purchaseItems.quantity'), '', 20, (quantity) => withAmount({ ...item, quantity }, notation.read, notation.locale))}
        {field('unit', t('purchaseItems.unit'), '', 12, (unit) => ({ ...item, unit: unit.toUpperCase() }))}
        {field('unitPrice', t('purchaseItems.unitPrice'), '', 20, (unitPrice) => withAmount({ ...item, unitPrice }, notation.read, notation.locale))}
        {field('amount', t('purchaseItems.amount'), '', 20, (amount) => ({ ...item, amount }))}
      </div>
      <p aria-live="polite" className="text-xs text-destructive empty:hidden">
        {wrong.includes('description')
          ? t('purchaseItems.needsDescription')
          : wrong.length > 0 && t('common.invalidAmount', { example: formatAmountInput(1234.5, notation.locale, 2, 2) })}
      </p>
      <div className="flex justify-between gap-2">
        <Button type="button" variant="ghost" className="h-11 text-destructive hover:text-destructive sm:h-9" onClick={onRemove}>
          <Trash2 />{t('purchaseItems.removeItem')}
        </Button>
        <Button type="button" variant="outline" className="h-11 sm:h-9" onClick={onDone}>{t('purchaseItems.done')}</Button>
      </div>
    </div>
  )
}

function Totals({ draft, notation, disabled, onChange }: {
  draft: Draft
  notation: AmountNotation
  disabled: boolean
  onChange: (draft: Draft) => void
}) {
  const { t } = useTranslation()
  const { mask } = usePrivacyMode()
  const id = useId()
  const [open, setOpen] = useState(false)
  const wrong = totalErrors(draft, notation.read)
  const labels: Record<TotalField, string> = {
    total: t('purchaseItems.total'), discount: t('purchaseItems.discountField'), extra: t('purchaseItems.extra'),
  }
  if (open && !disabled) {
    return (
      <div className="space-y-3 rounded-md border bg-card p-3">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          {(['total', 'discount', 'extra'] as const).map((name) => (
            <div key={name} className="space-y-1">
              <Label htmlFor={`${id}-${name}`} className="text-xs">{labels[name]}</Label>
              <Input
                id={`${id}-${name}`}
                className="h-11 sm:h-9"
                inputMode="decimal"
                autoComplete="off"
                maxLength={20}
                value={draft[name]}
                aria-invalid={wrong.includes(name) || undefined}
                onChange={(event) => onChange({ ...draft, [name]: event.target.value })}
              />
            </div>
          ))}
        </div>
        <p aria-live="polite" className="text-xs text-destructive empty:hidden">
          {wrong.length > 0 && t('common.invalidAmount', { example: formatAmountInput(1234.5, notation.locale, 2, 2) })}
        </p>
        <div className="flex justify-end">
          <Button type="button" variant="outline" className="h-11 sm:h-9" onClick={() => setOpen(false)}>{t('purchaseItems.done')}</Button>
        </div>
      </div>
    )
  }
  const shown = (['discount', 'extra', 'total'] as const).filter((name) => name === 'total' || draft[name].trim())
  return (
    <div className="-mx-2">
      <button type="button" disabled={disabled} onClick={() => setOpen(true)} className={ROW}>
        <span className="min-w-0 flex-1">
          {shown.map((name) => {
            const value = notation.read(draft[name])
            return (
              <span key={name} className="flex justify-between gap-3 text-sm">
                <span className={name === 'total' ? 'font-medium' : 'text-muted-foreground'}>{labels[name]}</span>
                <span className={`tabular-nums ${name === 'total' && value !== null ? 'font-medium' : 'text-muted-foreground'}`}>
                  {value === null
                    ? t('purchaseItems.notInformed')
                    : mask(formatCurrency(name === 'discount' ? -value : value, draft.currency, notation.locale))}
                </span>
              </span>
            )
          })}
        </span>
        <EditMark disabled={disabled} />
      </button>
    </div>
  )
}

/** What the lines add up to, against the receipt's total. */
export function CheckLine({ draft, notation }: { draft: Draft; notation: AmountNotation }) {
  const { t } = useTranslation()
  const { mask } = usePrivacyMode()
  const { sum, difference } = checkOf(draft, notation.read)
  const money = (value: number) => mask(formatCurrency(value, draft.currency, notation.locale))
  return (
    <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 text-sm" aria-live="polite">
      <span>{t('purchaseItems.sum', { amount: money(sum) })}</span>
      {difference !== null && (
        <span className={`inline-flex items-center gap-1.5 ${difference === 0 ? GOOD : WARN}`}>
          {difference === 0 ? <Check size={16} aria-hidden="true" /> : <AlertTriangle size={16} aria-hidden="true" />}
          {difference === 0
            ? t('purchaseItems.matches')
            : t(difference > 0 ? 'purchaseItems.short' : 'purchaseItems.over', { amount: money(Math.abs(difference)) })}
        </span>
      )}
    </div>
  )
}
