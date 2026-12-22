// Bills to pay and to receive (ADR F0019). Kept in its own file, types and
// requests included, so the fork's page stays out of the shared `api.ts` and
// `types/index.ts`.
import type { TFunction } from 'i18next'
import api from '@/lib/api'
import { extractApiError } from '@/lib/api-errors'
import { normalizeText } from '@/lib/utils'
import type { Transaction } from '@/types'

export type BillDirection = 'pay' | 'receive'
/** `scheduled`: covered by a debit or credit the bank will only carry out later. */
export type BillStatus = 'open' | 'partial' | 'scheduled' | 'paid' | 'skipped'

/** Decimal amounts arrive as strings. */
export interface BillPayment {
  /** Null for a charge the recurring item matched on its own. */
  id: string | null
  amount: string
  paid_on: string
  transaction_id: string | null
  transaction_description: string | null
  automatic: boolean
  /** The transaction is pending at the bank and dated after today. */
  scheduled: boolean
}

/** A transaction a category's month sums, or lists and leaves out (ADR F0030). */
export interface BillPart {
  transaction_id: string
  date: string
  description: string
  /** A refund is negative. */
  amount: string
  account_id: string
  pending: boolean
  installment_number: number | null
  installment_total: number | null
  /** `recurring`: linked to a recurring item, which is its own bill. */
  left_out: 'recurring' | null
  left_out_name: string | null
}

export interface Bill {
  /** `r:<recurring id>:<due date>`, `b:<bill id>` or `c:<setting>:<due date>:<card>`. */
  key: string
  /**
   * `card`: a credit card's bill, read from the card and never paid here.
   * `category`: what a category's payee owes back for the month (ADR F0030).
   */
  source: 'recurring' | 'one_off' | 'card' | 'category'
  recurring_id: string | null
  bill_id: string | null
  description: string
  /** The payee on the other side, and its name to show. */
  payee_id: string | null
  payee_name: string | null
  direction: BillDirection
  due_date: string
  amount: string
  currency: string
  paid_amount: string
  remaining: string
  status: BillStatus
  overdue: boolean
  responsible_user_id: string | null
  account_id: string | null
  category_id: string | null
  notes: string | null
  /** Which installment of a recurring series this is, and of how many; null when not numbered. */
  installment_number: number | null
  installment_total: number | null
  /** A card's bill whose cycle has not closed: the amount so far. */
  card_open: boolean
  /** A recurring bill charged on this card: it leaves with the card's bill. */
  on_card: string | null
  /** A category's month: its setting, the card whose bill it follows, whether it still takes rows, and its rows. */
  receivable_id?: string | null
  card_name?: string | null
  period_open?: boolean
  parts?: BillPart[]
  payments: BillPayment[]
}

export interface BillTotals {
  currency: string
  to_pay: string
  paid: string
  to_receive: string
  received: string
}

export interface BillPerson {
  user_id: string
  name: string
}

export interface Bills {
  month: string
  items: Bill[]
  totals: BillTotals[]
  overdue_count: number
  people: BillPerson[]
}

export interface BillCandidate {
  id: string
  date: string
  description: string
  amount: string
  currency: string
  account_id: string
  /** What is still free to share among bills. */
  free: string
}

/** A new bill filled in from somewhere else, such as a transaction. */
export interface BillDraft {
  description: string
  payee_id: string | null
  direction: BillDirection
  amount: string
  currency: string
  due_date: string
  account_id: string | null
  category_id: string | null
  /** The transaction it came from: offered to pay it on saving. */
  transaction_id?: string
}

/** A one-off bill filled in from a transaction (ADR F0019). */
export function billDraftOf(tx: Transaction): BillDraft {
  return {
    description: tx.description,
    payee_id: tx.payee_id,
    direction: tx.type === 'credit' ? 'receive' : 'pay',
    amount: Math.abs(Number(tx.amount)).toFixed(2),
    currency: tx.currency,
    due_date: tx.date,
    account_id: tx.account_id,
    category_id: tx.category_id,
    transaction_id: tx.id,
  }
}

export interface BillInput {
  description: string
  payee_id: string | null
  direction: BillDirection
  amount: string
  currency: string
  due_date: string
  account_id: string | null
  category_id: string | null
  responsible_user_id: string | null
  notes: string | null
}

/** The occurrence due on `due_date` is installment `number` of `total`. */
export interface BillInstallment {
  due_date: string
  number: number
  total: number | null
}

/** "04/12", "37/350" or, with no known end, "4"; null when the bill is not numbered. */
export function installmentLabel(bill: Pick<Bill, 'installment_number' | 'installment_total'>): string | null {
  const number = bill.installment_number
  if (number == null) return null
  const total = bill.installment_total
  if (total == null) return String(number)
  return `${String(number).padStart(2, '0')}/${String(total).padStart(2, '0')}`
}

/**
 * The installment fields as typed: both empty clears it; a number alone
 * numbers a series with no end. Null when what was typed cannot be saved.
 */
export function readInstallment(
  numberText: string,
  totalText: string,
  dueDate: string,
): { installment: BillInstallment | null } | null {
  const number = numberText.trim()
  const total = totalText.trim()
  if (!number && !total) return { installment: null }
  const whole = (text: string) => (/^\d{1,4}$/.test(text) ? Number(text) : null)
  const n = whole(number)
  const t = total ? whole(total) : null
  if (n == null || n < 1 || (total && (t == null || t < n))) return null
  return { installment: { due_date: dueDate, number: n, total: t } }
}

/** One bill a payment goes to: a one-off by id, an occurrence by its due date, or a category's month. */
export type BillTarget =
  | { bill_id: string }
  | { recurring_id: string; due_date: string }
  | { receivable_id: string; due_date: string; account_id: string | null }

export interface BillAllocation {
  target: BillTarget
  /** Empty for what is still owed. */
  amount?: string
}

export function targetOf(bill: Bill): BillTarget {
  if (bill.bill_id) return { bill_id: bill.bill_id }
  if (bill.receivable_id) {
    return { receivable_id: bill.receivable_id, due_date: bill.due_date, account_id: bill.account_id }
  }
  return { recurring_id: bill.recurring_id as string, due_date: bill.due_date }
}

/** A category whose spending a payee owes back each month (ADR F0030). */
export interface CategoryReceivable {
  category_id: string
  payee_id: string | null
  /** The member who charges the payee. */
  responsible_user_id: string | null
  /** Owed the month after the one it was paid in. */
  next_month: boolean
  /** Every month one line due on this day; null follows each card's bill. */
  due_day: number | null
  is_active: boolean
}

export type CategoryReceivableInput = Omit<CategoryReceivable, 'category_id'>

/** "3/10" for a part that names its installment, else null. */
export function partInstallment(part: Pick<BillPart, 'installment_number' | 'installment_total'>): string | null {
  if (part.installment_number == null || part.installment_total == null) return null
  return `${part.installment_number}/${part.installment_total}`
}

/** The parts a category's month sums, then those it lists and leaves out. */
export function countedParts(bill: Bill): BillPart[] {
  return (bill.parts ?? []).filter((part) => !part.left_out)
}

/** Opens the Transactions page on one transaction's day and account, the row flashed. */
export function transactionLink(part: Pick<BillPart, 'transaction_id' | 'date' | 'account_id'>): string {
  const params = new URLSearchParams({
    account_id: part.account_id, from: part.date, to: part.date, highlight: part.transaction_id,
  })
  return `/transactions?${params}`
}

export const billsApi = {
  list: async (month: string): Promise<Bills> => {
    const { data } = await api.get('/bills', { params: { month: `${month}-01` } })
    return data
  },
  candidates: async (direction: BillDirection, around: string, q?: string): Promise<BillCandidate[]> => {
    const { data } = await api.get('/bills/candidates', { params: { direction, around, q: q || undefined } })
    return data
  },
  /** Saves a one-off bill and answers its id. */
  create: async (bill: BillInput): Promise<string> => {
    const { data } = await api.post('/bills', bill)
    return data?.id
  },
  update: async (id: string, bill: BillInput): Promise<void> => {
    await api.put(`/bills/${id}`, bill)
  },
  remove: async (id: string): Promise<void> => {
    await api.delete(`/bills/${id}`)
  },
  setDetail: async (
    recurringId: string,
    detail: {
      payee_id: string | null
      responsible_user_id: string | null
      /** Null clears the numbering. */
      installment: BillInstallment | null
    },
  ): Promise<void> => {
    await api.put(`/bills/recurring/${recurringId}`, detail)
  },
  pay: async (payment: {
    transaction_id?: string
    paid_on?: string
    allocations: BillAllocation[]
  }): Promise<void> => {
    await api.post('/bills/payments', {
      transaction_id: payment.transaction_id,
      paid_on: payment.paid_on,
      allocations: payment.allocations.map(({ target, amount }) => ({ ...target, amount })),
    })
  },
  removePayment: async (id: string): Promise<void> => {
    await api.delete(`/bills/payments/${id}`)
  },
  skip: async (recurringId: string, dueDate: string): Promise<void> => {
    await api.post('/bills/skips', { recurring_id: recurringId, due_date: dueDate })
  },
  unskip: async (recurringId: string, dueDate: string): Promise<void> => {
    await api.delete(`/bills/skips/${recurringId}/${dueDate}`)
  },
  categoryReceivables: async (): Promise<CategoryReceivable[]> => {
    const { data } = await api.get('/bills/category-receivables')
    return data
  },
  setCategoryReceivable: async (categoryId: string, setting: CategoryReceivableInput): Promise<CategoryReceivable> => {
    const { data } = await api.put(`/bills/category-receivables/${categoryId}`, setting)
    return data
  },
}

const ERROR_CODES = new Set([
  'bill_already_paid', 'bill_over_allocated', 'bill_currency_mismatch', 'bill_not_an_occurrence',
  'bill_responsible_not_member', 'bill_named_twice', 'bill_not_found', 'bill_payee_not_found',
  'bill_installment_skipped', 'bill_receivable_needs_payee', 'bill_category_not_found',
])

/** The API names what went wrong with a code; the words are ours. */
export function billError(error: unknown, t: TFunction): string {
  const detail = (error as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
  if (typeof detail === 'string' && ERROR_CODES.has(detail)) return t(`bills.errors.${detail}`)
  return extractApiError(error, t('common.error'))
}

export type BillFilter = 'all' | BillDirection

/** Money going out reads red and minus, money coming in green and plus, as on Transactions. */
export const DIRECTION_LOOK: Record<BillDirection, { sign: string; text: string; bar: string }> = {
  pay: { sign: '\u2212', text: 'text-rose-700 dark:text-rose-400', bar: 'bg-rose-600 dark:bg-rose-400' },
  receive: { sign: '+', text: 'text-emerald-700 dark:text-emerald-400', bar: 'bg-emerald-600 dark:bg-emerald-400' },
}

/**
 * The words for a bill's money follow its direction: "paid" for what is
 * paid, "received" for what comes in. Passed as i18next's `context`, which
 * picks the `_receive` key and falls back to the plain one.
 */
export function moneyContext(direction: BillDirection): { context?: 'receive' } {
  return direction === 'receive' ? { context: 'receive' } : {}
}

/** The bills a filter keeps, in the order the server gave. */
export function filterBills(items: Bill[], filter: BillFilter): Bill[] {
  return filter === 'all' ? items : items.filter((bill) => bill.direction === filter)
}

/** Open bills a transaction could pay together: same direction and currency, not a card's. */
export function payableTogether(items: Bill[], direction: BillDirection, currency: string): Bill[] {
  return items.filter(
    (bill) => bill.source !== 'card'
      && bill.direction === direction
      && bill.currency === currency
      && (bill.status === 'open' || bill.status === 'partial'),
  )
}

/**
 * Shares a transaction's free amount among the chosen bills, in order, each
 * taking what it still owes until the money runs out. Cents, to stay exact.
 */
export function shareOut(free: number, bills: Bill[]): Record<string, number> {
  let left = Math.round(free * 100)
  const shares: Record<string, number> = {}
  for (const bill of bills) {
    const owed = Math.round(Number(bill.remaining) * 100)
    const share = Math.min(owed, left)
    shares[bill.key] = share / 100
    left -= share
  }
  return shares
}

/** What a row's badge says: late wins over the status it would have. */
export type BillSituation = 'open' | 'overdue' | 'partial' | 'scheduled' | 'paid' | 'skipped'
export const BILL_SITUATIONS: BillSituation[] = ['overdue', 'open', 'partial', 'scheduled', 'paid', 'skipped']

export function situationOf(bill: Bill): BillSituation {
  return bill.overdue ? 'overdue' : bill.status
}

/** The person filter's choice for a bill nobody looks after. */
export const NOBODY = '__nobody__'

/** The page's filters; each list empty means any. */
export interface BillQuery {
  direction: BillFilter
  search: string
  situations: string[]
  people: string[]
  payees: string[]
  /** Where a bill comes from: a recurring item, a one-off bill or a card. */
  sources: string[]
}

export const NO_BILL_QUERY: BillQuery = {
  direction: 'all', search: '', situations: [], people: [], payees: [], sources: [],
}

/** Every place a bill comes from, in the order the filter lists them. */
export const BILL_SOURCES: Bill['source'][] = ['recurring', 'one_off', 'card', 'category']

const SOURCES_KEY = 'securo:bills:sources'

/** The sources chosen on the last visit, so hiding card bills sticks. */
export function rememberedSources(): string[] {
  try {
    const saved = JSON.parse(localStorage.getItem(SOURCES_KEY) ?? '[]')
    return Array.isArray(saved) ? saved.filter((value) => (BILL_SOURCES as string[]).includes(value)) : []
  } catch {
    return []
  }
}

export function rememberSources(sources: string[]): void {
  try {
    if (sources.length) localStorage.setItem(SOURCES_KEY, JSON.stringify(sources))
    else localStorage.removeItem(SOURCES_KEY)
  } catch {
    // Storage off (private mode): the choice lasts for the visit only.
  }
}

const PEOPLE_KEY = 'securo:bills:who'

/** Each workspace keeps its own choice: the people are its members. */
function peopleKey(workspaceId: string | null | undefined): string {
  return workspaceId ? `${PEOPLE_KEY}:${workspaceId}` : PEOPLE_KEY
}

/** The people chosen on the last visit to this workspace's bills. */
export function rememberedPeople(workspaceId: string | null | undefined): string[] {
  try {
    const saved = JSON.parse(localStorage.getItem(peopleKey(workspaceId)) ?? '[]')
    return Array.isArray(saved) ? saved.filter((value): value is string => typeof value === 'string' && !!value) : []
  } catch {
    return []
  }
}

export function rememberPeople(workspaceId: string | null | undefined, people: string[]): void {
  try {
    if (people.length) localStorage.setItem(peopleKey(workspaceId), JSON.stringify(people))
    else localStorage.removeItem(peopleKey(workspaceId))
  } catch {
    // Storage off (private mode): the choice lasts for the visit only.
  }
}

/** The filters narrow each other; several values of one filter add up. */
export function queryBills(items: Bill[], query: BillQuery): Bill[] {
  const words = normalizeText(query.search.trim()).split(/\s+/).filter(Boolean)
  return filterBills(items, query.direction).filter((bill) => {
    if (query.situations.length && !query.situations.includes(situationOf(bill))) return false
    if (query.people.length && !query.people.includes(bill.responsible_user_id ?? NOBODY)) return false
    if (query.payees.length && !query.payees.includes(bill.payee_id ?? '')) return false
    if (query.sources.length && !query.sources.includes(bill.source)) return false
    if (!words.length) return true
    const parts = (bill.parts ?? []).map((part) => part.description)
    const text = normalizeText([bill.description, bill.payee_name, bill.notes, bill.card_name, ...parts].filter(Boolean).join(' '))
    return words.every((word) => text.includes(word))
  })
}

/** The payees named on the listed bills, sorted by name, for the filter's options. */
export function payeesOf(items: Bill[]): { value: string; name: string }[] {
  const names = new Map<string, string>()
  for (const bill of items) {
    if (bill.payee_id) names.set(bill.payee_id, bill.payee_name ?? '')
  }
  return [...names].map(([value, name]) => ({ value, name })).sort((a, b) => a.name.localeCompare(b.name))
}

/**
 * The month's totals for one currency over the bills shown, so the cards
 * follow the filters. As on the server: only bills due in the month itself,
 * skipped ones and those charged on a card left out, a paid bill counted whole.
 */
export function totalsOf(items: Bill[], monthStart: string, currency: string): BillTotals {
  const cents = { to_pay: 0, paid: 0, to_receive: 0, received: 0 }
  for (const bill of items) {
    if (bill.currency !== currency || bill.due_date < monthStart || bill.status === 'skipped') continue
    // A bill charged on a card is in the card's bill already.
    if (bill.on_card) continue
    const amount = Math.round(Number(bill.amount) * 100)
    const settled = bill.status === 'paid' ? amount : Math.round(Number(bill.paid_amount) * 100)
    if (bill.direction === 'pay') {
      cents.to_pay += amount
      cents.paid += settled
    } else {
      cents.to_receive += amount
      cents.received += settled
    }
  }
  const money = (value: number) => (value / 100).toFixed(2)
  return {
    currency,
    to_pay: money(cents.to_pay),
    paid: money(cents.paid),
    to_receive: money(cents.to_receive),
    received: money(cents.received),
  }
}
