// The admin's page about supermarket prices (ADR F0072).
import { isAxiosError } from 'axios'
import type { TFunction } from 'i18next'

import api from '@/lib/api'

export interface MarketState {
  key: string
  name: string
  city: string
  on: boolean
  /** False for one that publishes flyers where there is no OCR to read them. */
  can_read: boolean
  /** The last day tried. */
  day: string | null
  today: boolean
  status: 'ok' | 'failed' | null
  error_code: string | null
  finished_at: string | null
  offers: number
  /** Null for one that answers its prices without flyers. */
  flyers_read: number | null
  flyers_waiting: number
  flyers_failed: number
}

export interface PairQuestion {
  id: string
  one: { name: string; supermarkets: string[] }
  other: { name: string; supermarkets: string[] }
  suggestion: 'same' | 'different' | 'unsure' | null
}

export type PriceUnit = 'KG' | 'UN'

export interface OfferQuestion {
  id: string
  supermarket: string
  name: string
  price: string
  /** What the other reading saw, when it is another price. */
  other_price: string | null
  currency: string
  unit: PriceUnit
  valid_until: string
  flyer_url: string
}

export interface Answered {
  id: string
  kind: 'pair' | 'offer'
  answer: 'same' | 'different' | 'use' | 'leave_out'
  by_rule: boolean
  answered_at: string
  one: string
  other: string | null
  price: string | null
  currency: string | null
}

export interface SupermarketAdminState {
  collect: boolean
  markets: MarketState[]
  suggester: {
    available: boolean
    connection_id: string | null
    /** Its name, when it is another admin's. */
    others_name: string | null
    error_code: string | null
    choices: { id: string; name: string; model: string }[]
  }
  pairs: PairQuestion[]
  offers: OfferQuestion[]
  answered: Answered[]
}

export interface SupermarketChoices {
  collect?: boolean
  markets?: Record<string, boolean>
  connection_id?: string | null
}

export type OfferAnswer = { use: false } | { use: true; name?: string; price?: string; unit?: PriceUnit }

export const SUPERMARKET_ADMIN_KEY = ['admin', 'supermarket-prices']

const URL = '/admin/supermarket-prices'

export const supermarketAdminApi = {
  get: async (): Promise<SupermarketAdminState> => (await api.get(URL)).data,
  save: async (choices: SupermarketChoices): Promise<SupermarketAdminState> => (await api.patch(URL, choices)).data,
  answerPair: async (id: string, answer: 'same' | 'different'): Promise<void> => {
    await api.post(`${URL}/pairs/${id}/answer`, { answer })
  },
  answerOffer: async (id: string, answer: OfferAnswer): Promise<void> => {
    await api.post(`${URL}/offers/${id}/answer`, answer)
  },
  undo: async ({ kind, id }: Pick<Answered, 'kind' | 'id'>): Promise<void> => {
    await api.delete(`${URL}/${kind === 'pair' ? 'pairs' : 'offers'}/${id}/answer`)
  },
}

export function supermarketAdminError(t: TFunction, error: unknown): string {
  // Another admin, or another tab, got there first.
  const settled = isAxiosError(error) && (error.response?.status === 409 || error.response?.status === 404)
  return t(settled ? 'supermarketAdmin.alreadyAnswered' : 'common.error')
}

const FAILURES: Record<string, string> = {
  refused: 'refused', unavailable: 'unavailable', ocr_down: 'reader', ocr_unavailable: 'reader',
}

/** Why a supermarket was not read, in words. */
export function failureText(t: TFunction, code: string | null): string {
  return t(`supermarketAdmin.failed_${FAILURES[code ?? ''] ?? 'changed'}`)
}
