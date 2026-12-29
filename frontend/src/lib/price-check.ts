// Comparing a product's price (ADR F0046). Types and requests are kept here,
// so the fork's screen stays out of the shared `api.ts`.
import type { TFunction } from 'i18next'

import { errorFromResponse } from '@/hooks/use-document-extraction'
import api from '@/lib/api'
import { readErrorMessage } from '@/lib/purchase-items'

export interface Product {
  name: string | null
  brand: string | null
  line: string | null
  size: string | null
}

/** Decimal values arrive as strings. */
export interface PastPurchase {
  shop: string
  date: string
  description: string
  price: string
  currency: string
  unit_price: string | null
  unit: string | null
  lowest: boolean
}

export interface Listing {
  title: string
  shop: string
  price: string
  unit_price: string | null
  unit: string | null
  units: number | null
  each: string | null
  url: string | null
  thumbnail: string | null
  verdict: 'same' | 'pack' | 'variant' | 'unsure'
  cheapest: boolean
  suspicious: boolean
}

export interface PriceCheck {
  id: string
  status: 'reading' | 'read' | 'comparing' | 'done' | 'failed'
  error_code: string | null
  product: Product | null
  store_price: string | null
  store_unit_price: string | null
  unit: string | null
  /** Null until they were looked for. */
  past: PastPurchase[] | null
  searched_at: string | null
  same: Listing[]
  packs: Listing[]
  others: Listing[]
  /** Whether the server kept its photo. */
  has_photo: boolean
  created_at: string
}

export interface RecentCheck {
  id: string
  label: string
  cheapest: string | null
  has_photo: boolean
  updated_at: string
}

export interface KeyStatus {
  has_key: boolean
  invalid: boolean
  can_store_secrets: boolean
}

export interface CompareRequest extends Product {
  name: string
  store_price: string | null
  fresh?: boolean
}

const BASE = '/price-checks'

export const priceCheckApi = {
  recent: async (): Promise<RecentCheck[]> => (await api.get(BASE)).data,
  get: async (id: string): Promise<PriceCheck> => (await api.get(`${BASE}/${id}`)).data,
  photoUrl: async (id: string, thumbnail = false): Promise<string> =>
    URL.createObjectURL((await api.get(`${BASE}/${id}/photo`, { responseType: 'blob', ...(thumbnail && { params: { thumbnail } }) })).data),
  remove: async (id: string): Promise<void> => {
    await api.delete(`${BASE}/${id}`)
  },
  sendPhoto: async (photo: File): Promise<PriceCheck> => {
    const form = new FormData()
    form.append('file', photo)
    return (await api.post(`${BASE}/photo`, form)).data
  },
  /** Without an id, a product typed by hand. */
  compare: async (id: string | null, product: CompareRequest): Promise<PriceCheck> =>
    (await api.post(id ? `${BASE}/${id}/compare` : BASE, product)).data,
  keyStatus: async (): Promise<KeyStatus> => (await api.get(`${BASE}/key`)).data,
  usage: async (): Promise<{ searches_left: number | null; error_code: string | null }> =>
    (await api.get(`${BASE}/key/usage`)).data,
  saveKey: async (key: string): Promise<void> => {
    try {
      await api.put(`${BASE}/key`, { key })
    } catch (error) {
      // Not the Axios error itself: it holds the request, with the key.
      const { status, data } = (error as { response?: { status?: number; data?: unknown } }).response ?? {}
      throw Object.assign(new Error('key not saved'), { response: { status, data } })
    }
  },
  removeKey: async (): Promise<void> => {
    await api.delete(`${BASE}/key`)
  },
}

export const RECENT_CHECKS_KEY = 'price-checks'
export const PRICE_CHECK_KEY = 'price-check'
export const SEARCH_KEY_KEY = 'price-check-key'
export const SEARCH_USAGE_KEY = 'price-check-usage'

export const PRODUCT_PHOTO_TYPES = ['image/jpeg', 'image/png', 'image/webp']

export function isBusy(check: PriceCheck | undefined): boolean {
  return check?.status === 'reading' || check?.status === 'comparing'
}

/** The product in words, each part said once (as the server searches it). */
export function productLabel(product: Product | null): string {
  let label = ''
  for (const part of [product?.name, product?.brand, product?.line, product?.size]) {
    if (part && !` ${label} `.toLowerCase().includes(` ${part} `.toLowerCase())) label = `${label} ${part}`.trim()
  }
  return label
}

export type Conclusion =
  | { kind: 'onlineCheaper' | 'storeCheaper' | 'onlineOnly'; amount: number }
  | { kind: 'equal' | 'notFound' | 'notSearched' }

/** Where it is worth buying: the shop's tag against the cheapest certain listing. */
export function conclude(check: PriceCheck): Conclusion {
  const online = check.same.find((listing) => listing.cheapest)
  if (!online) return { kind: check.searched_at ? 'notFound' : 'notSearched' }
  if (!check.store_price) return { kind: 'onlineOnly', amount: Number(online.price) }
  // In cents, so 44.90 - 34.99 is 9.91.
  const cents = Math.round(Number(check.store_price) * 100) - Math.round(Number(online.price) * 100)
  if (cents === 0) return { kind: 'equal' }
  return { kind: cents > 0 ? 'onlineCheaper' : 'storeCheaper', amount: Math.abs(cents) / 100 }
}

const OWN_ERRORS = new Set([
  'key_missing', 'key_rejected', 'quota_exhausted', 'search_failed', 'no_product', 'not_a_photo', 'busy',
])

export function priceCheckErrorMessage(t: TFunction, code: string | null | undefined): string {
  if (code === 'cannot_store') return t('providerCredentials.cannotStore')
  return code && OWN_ERRORS.has(code) ? t(`priceCheck.errors.${code}`) : readErrorMessage(t, code)
}

export function priceCheckError(t: TFunction, error: unknown): string {
  const response = (error as { response?: { status?: number; data?: { detail?: { code?: string } } } })?.response
  const code = response?.data?.detail?.code
  if (response?.status === 429) return t('priceCheck.errors.too_many')
  if (response?.status === 413) return t('documentAi.errors.file_too_large')
  if (code && (OWN_ERRORS.has(code) || code === 'cannot_store')) return priceCheckErrorMessage(t, code)
  // An address the app doesn't know, or a request that never arrived.
  return typeof code === 'string' ? errorFromResponse(t, error) : t('common.error')
}
