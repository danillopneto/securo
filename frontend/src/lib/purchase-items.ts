// The items of a purchase (ADR F0035). Kept in its own file, types and
// requests included, so the fork's screen stays out of the shared `api.ts`
// and `types/index.ts`.
import type { TFunction } from 'i18next'

import { documentErrorMessage, errorFromResponse } from '@/hooks/use-document-extraction'
import api from '@/lib/api'
import { formatAmountInput, toCents } from '@/lib/format'

/** Decimal values arrive as strings. */
export interface PurchaseItem {
  description: string
  quantity: string | null
  /** As printed, in capitals: KG, UN. */
  unit: string | null
  unit_price: string | null
  /** Null for a line printed without a price, such as part of a combo. */
  amount: string | null
}

export interface PurchaseItemsContent {
  items: PurchaseItem[]
  /** The receipt's, which abroad is not the transaction's. */
  currency: string
  total: string | null
  discount: string
  extra: string
}

export interface PurchaseItems {
  transaction_id: string
  saved: PurchaseItemsContent | null
  read: {
    status: 'pending' | 'processing' | 'done' | 'failed'
    attachment_ids: string[]
    error_code: string | null
  } | null
  /** What a read found, for the person to correct and save. */
  proposal: PurchaseItemsContent | null
  /** Answering a save: the note it left on a transaction without one (ADR F0070). */
  note?: string | null
}

export const purchaseItemsApi = {
  /** The transactions that have items. */
  index: async (): Promise<string[]> => (await api.get('/purchase-items')).data.transaction_ids,
  get: async (transactionId: string): Promise<PurchaseItems> => (await api.get(`/purchase-items/${transactionId}`)).data,
  save: async (transactionId: string, content: PurchaseItemsContent): Promise<PurchaseItems> =>
    (await api.put(`/purchase-items/${transactionId}`, content)).data,
  read: async (transactionId: string, attachmentIds: string[]): Promise<PurchaseItems> =>
    (await api.post(`/purchase-items/${transactionId}/read`, { attachment_ids: attachmentIds })).data,
  discardRead: async (transactionId: string): Promise<void> => {
    await api.delete(`/purchase-items/${transactionId}/read`)
  },
}

export const PURCHASE_ITEMS_KEY = 'purchase-items'

/** As many photos as one read takes. */
export const MAX_PHOTOS = 12
/** No HEIC: asked for these, an iPhone converts its photos to JPEG. */
export const PHOTO_TYPES = ['image/jpeg', 'image/png', 'image/webp', 'application/pdf']

export function isReading(data: PurchaseItems | undefined): boolean {
  return data?.read?.status === 'pending' || data?.read?.status === 'processing'
}

const OWN_ERRORS = new Set(['no_items', 'too_many_photos', 'photo_missing', 'already_reading', 'changed_meanwhile'])

export function readErrorMessage(t: TFunction, code: string | null | undefined): string {
  return code && OWN_ERRORS.has(code) ? t(`purchaseItems.errors.${code}`) : documentErrorMessage(t, code)
}

export function purchaseItemsError(t: TFunction, error: unknown): string {
  const detail = (error as { response?: { data?: { detail?: { code?: string } } } })?.response?.data?.detail
  return detail?.code && OWN_ERRORS.has(detail.code) ? readErrorMessage(t, detail.code) : errorFromResponse(t, error)
}

// --- Editing ----------------------------------------------------------------

/** A line as it is typed: every value is text in the form's notation. */
export interface DraftItem {
  key: string
  description: string
  quantity: string
  unit: string
  unitPrice: string
  amount: string
}

export interface Draft {
  items: DraftItem[]
  currency: string
  total: string
  discount: string
  extra: string
}

type Read = (text: string) => number | null

let nextKey = 0
export function emptyItem(): DraftItem {
  nextKey += 1
  return { key: `item-${nextKey}`, description: '', quantity: '', unit: '', unitPrice: '', amount: '' }
}

export function draftOf(content: PurchaseItemsContent, locale: string): Draft {
  const write = (value: string | null, places: number) =>
    value === null ? '' : formatAmountInput(Number(value), locale, places)
  const money = (value: string | null) => (value === null ? '' : formatAmountInput(Number(value), locale, 2, 2))
  const zeroless = (value: string) => (Number(value) === 0 ? '' : money(value))
  return {
    items: content.items.map((item) => ({
      ...emptyItem(),
      description: item.description,
      quantity: write(item.quantity, 3),
      unit: item.unit ?? '',
      unitPrice: item.unit_price === null ? '' : formatAmountInput(Number(item.unit_price), locale, 4, 2),
      amount: money(item.amount),
    })),
    currency: content.currency,
    total: money(content.total),
    discount: zeroless(content.discount),
    extra: zeroless(content.extra),
  }
}

/** With a quantity and a price each, the line's price follows. */
export function withAmount(item: DraftItem, read: Read, locale: string): DraftItem {
  const quantity = read(item.quantity)
  const unitPrice = read(item.unitPrice)
  if (quantity === null || unitPrice === null) return item
  const amount = toCents(quantity * unitPrice)
  return amount === null ? item : { ...item, amount: formatAmountInput(amount, locale, 2, 2) }
}

export type ItemField = 'description' | 'quantity' | 'unitPrice' | 'amount'

const isBlank = (item: DraftItem) =>
  ![item.description, item.quantity, item.unit, item.unitPrice, item.amount].some((text) => text.trim())

/** What in a line cannot be saved as typed. A line left empty is dropped, not wrong. */
export function itemErrors(item: DraftItem, read: Read): ItemField[] {
  if (isBlank(item)) return []
  const wrong: ItemField[] = []
  if (!item.description.trim()) wrong.push('description')
  const number = (field: 'quantity' | 'unitPrice' | 'amount', ok: (value: number) => boolean) => {
    if (!item[field].trim()) return
    const value = read(item[field])
    if (value === null || !ok(value)) wrong.push(field)
  }
  number('quantity', (value) => value >= 0.001 && value < 1e8)
  number('unitPrice', (value) => value >= 0 && value < 1e10)
  number('amount', (value) => Math.abs(value) < 1e12)
  return wrong
}

export type TotalField = 'total' | 'discount' | 'extra'

export function totalErrors(draft: Draft, read: Read): TotalField[] {
  return (['total', 'discount', 'extra'] as const).filter((field) => {
    if (!draft[field].trim()) return false
    const value = read(draft[field])
    return value === null || value < 0 || value >= 1e12
  })
}

/** The draft to send, or null while something in it cannot be read. */
export function contentOf(draft: Draft, read: Read): PurchaseItemsContent | null {
  if (totalErrors(draft, read).length || draft.items.some((item) => itemErrors(item, read).length)) return null
  const fixed = (text: string, places: number) => {
    const value = read(text)
    return value === null ? null : value.toFixed(places)
  }
  const total = fixed(draft.total, 2)
  return {
    items: draft.items.filter((item) => !isBlank(item)).map((item) => ({
      description: item.description.trim(),
      quantity: fixed(item.quantity, 3),
      unit: item.unit.trim() || null,
      unit_price: fixed(item.unitPrice, 4),
      amount: fixed(item.amount, 2),
    })),
    currency: draft.currency,
    total: total !== null && Number(total) > 0 ? total : null,
    discount: fixed(draft.discount, 2) ?? '0',
    extra: fixed(draft.extra, 2) ?? '0',
  }
}

/** The items against the receipt's total, added up in cents. */
export function checkOf(draft: Draft, read: Read): { sum: number; difference: number | null } {
  const cents = (text: string) => Math.round((toCents(read(text) ?? 0) ?? 0) * 100)
  const sum = draft.items.reduce((all, item) => all + cents(item.amount), 0)
  const total = cents(draft.total)
  return {
    sum: sum / 100,
    // Positive when the items fall short of the receipt.
    difference: total > 0 ? (total - (sum - cents(draft.discount) + cents(draft.extra))) / 100 : null,
  }
}

/** A price per unit keeps up to 4 decimals: fuel is priced past the cent. */
export function formatUnitPrice(value: number, currency: string, locale: string): string {
  try {
    return new Intl.NumberFormat(locale, {
      style: 'currency', currency, minimumFractionDigits: 2, maximumFractionDigits: 4,
    }).format(value)
  } catch {
    return `${currency} ${value}`
  }
}
