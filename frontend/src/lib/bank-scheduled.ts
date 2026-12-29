// A debit or credit the bank reports ahead of time, such as a scheduled
// payment (status PENDING at the provider): a synced row still pending and
// dated after today or, once its day came, one that arrived before that day.
// It reads as "projected", like a recurring occurrence, until the bank posts
// it. A pending row that arrived on its day or later already happened, and so
// did a card's purchase. The same rule as `is_scheduled` in
// `backend/app/services/bill_service.py` (ADR F0019). Kept in a fork file of
// its own so the upstream `transaction-status.ts` stays untouched.
import { localDateString } from '@/lib/date-utils'

type ScheduledCandidate = {
  source: string | null
  status: string | null
  date: string
  created_at?: string | null
}

export function isBankScheduled(
  transaction: ScheduledCandidate,
  accountType?: string | null,
  today: string = localDateString(),
): boolean {
  if (transaction.source !== 'sync' || transaction.status !== 'pending') return false
  if (transaction.date > today) return true
  if (accountType === 'credit_card' || !transaction.created_at) return false
  return localDateString(new Date(transaction.created_at)) < transaction.date
}
