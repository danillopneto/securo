// Receipts waiting for their transaction (ADR F0039). Types and requests are
// kept here, so the fork's screen stays out of the shared `api.ts`.
import type { TFunction } from 'i18next'

import { errorFromResponse } from '@/hooks/use-document-extraction'
import api from '@/lib/api'
import { readErrorMessage, type PurchaseItemsContent } from '@/lib/purchase-items'

export type ReceiptStatus = 'pending' | 'processing' | 'failed' | 'waiting' | 'review' | 'linking' | 'linked'
export type ReceiptReason = 'several' | 'unconfirmed' | 'has_receipt' | 'unread' | 'undone' | 'not_found'

export interface ReceiptCandidate {
  transaction_id: string
  date: string
  description: string
  amount: string
  currency: string
  type: 'debit' | 'credit'
  account_name: string
  attachments: number
  /** The shop's name or the card says it is this one. */
  confirmed: boolean
  /** How many the purchase was paid in, when `amount` is the first of them. */
  installments: number | null
}

/** Decimal values arrive as strings. */
export interface QueuedReceipt {
  id: string
  status: ReceiptStatus
  reason: ReceiptReason | null
  error_code: string | null
  files: { name: string; content_type: string; size: number }[]
  merchant: string | null
  purchased_on: string | null
  total: string | null
  currency: string | null
  kind: 'purchase' | 'refund'
  card_digits: string | null
  item_count: number
  /** What was read, or what a person made of it. */
  items: PurchaseItemsContent | null
  candidates: ReceiptCandidate[]
  transaction: ReceiptCandidate | null
  linked_by: 'auto' | 'person' | null
  linked_at: string | null
  items_state: 'saved' | 'proposed' | null
  created_at: string
}

export interface ReceiptQueue {
  receipts: QueuedReceipt[]
  max_photos: number
}

export interface ReceiptTransaction {
  account_id: string
  description: string
  amount: string
  date: string
  type: 'debit' | 'credit'
  currency: string | null
  category_id: string | null
}

const BASE = '/receipt-queue'

export const receiptQueueApi = {
  list: async (): Promise<ReceiptQueue> => (await api.get(BASE)).data,
  /** One receipt: its photos, from top to bottom. */
  send: async (photos: File[]): Promise<QueuedReceipt> => {
    const form = new FormData()
    photos.forEach((photo) => form.append('files', photo))
    return (await api.post(BASE, form)).data
  },
  fileUrl: async (id: string, position: number): Promise<string> =>
    URL.createObjectURL((await api.get(`${BASE}/${id}/files/${position}`, { responseType: 'blob' })).data),
  candidates: async (id: string, search: string): Promise<ReceiptCandidate[]> =>
    (await api.get(`${BASE}/${id}/candidates`, { params: search ? { search } : {} })).data,
  retry: async (id: string): Promise<QueuedReceipt> => (await api.post(`${BASE}/${id}/retry`)).data,
  saveItems: async (id: string, content: PurchaseItemsContent): Promise<QueuedReceipt> =>
    (await api.put(`${BASE}/${id}/items`, content)).data,
  link: async (id: string, transactionId: string): Promise<QueuedReceipt> =>
    (await api.post(`${BASE}/${id}/link`, { transaction_id: transactionId })).data,
  createTransaction: async (id: string, transaction: ReceiptTransaction): Promise<QueuedReceipt> =>
    (await api.post(`${BASE}/${id}/transaction`, transaction)).data,
  undo: async (id: string): Promise<QueuedReceipt> => (await api.post(`${BASE}/${id}/undo`)).data,
  discard: async (id: string): Promise<void> => {
    await api.delete(`${BASE}/${id}`)
  },
}

export const RECEIPT_QUEUE_KEY = 'receipt-queue'

export function isReceiptReading(receipt: QueuedReceipt): boolean {
  return receipt.status === 'pending' || receipt.status === 'processing'
}

/** What needs the person, what waits by itself, and what is done. */
export function groupReceipts(receipts: QueuedReceipt[]): Record<'review' | 'waiting' | 'linked', QueuedReceipt[]> {
  const groups = { review: [] as QueuedReceipt[], waiting: [] as QueuedReceipt[], linked: [] as QueuedReceipt[] }
  for (const receipt of receipts) {
    if (receipt.status === 'linked') groups.linked.push(receipt)
    else if (receipt.status === 'review' || receipt.status === 'failed') groups.review.push(receipt)
    else groups.waiting.push(receipt)
  }
  return groups
}

const OWN_ERRORS = new Set([
  'already_queued', 'queue_full', 'already_linked', 'not_a_receipt', 'too_many_attachments',
  'changed_meanwhile', 'too_many_photos', 'invalid_transaction',
])

export function receiptErrorMessage(t: TFunction, code: string | null | undefined): string {
  return code && OWN_ERRORS.has(code) ? t(`receipts.errors.${code}`) : readErrorMessage(t, code)
}

export function receiptError(t: TFunction, error: unknown): string {
  const response = (error as { response?: { status?: number; data?: { detail?: { code?: string } } } })?.response
  const code = response?.data?.detail?.code
  // The proxy in front refuses a request that is too big before the app sees it.
  if (response?.status === 413) return t('documentAi.errors.file_too_large')
  if (code === 'transaction_not_found') return t('receipts.errors.changed_meanwhile')
  return code && OWN_ERRORS.has(code) ? receiptErrorMessage(t, code) : errorFromResponse(t, error)
}
