// A debit or credit the bank reports ahead of time: a synced row still
// pending and dated after today, such as a scheduled payment (status
// PENDING at the provider). It reads as "projected", like a recurring
// occurrence, until the bank posts it. Kept in a fork file of its own so the
// upstream `transaction-status.ts` stays untouched.
import { localDateString } from '@/lib/date-utils'

type ScheduledCandidate = {
  source: string | null
  status: string | null
  date: string
}

export function isBankScheduled(transaction: ScheduledCandidate, today: string = localDateString()): boolean {
  return transaction.source === 'sync' && transaction.status === 'pending' && transaction.date > today
}
