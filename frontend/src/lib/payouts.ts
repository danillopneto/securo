// Payouts (ADR F0012): dividends, interest and other money investments paid.
// Kept in its own file, types and requests included, so the fork's page stays
// out of the shared `api.ts` and `types/index.ts`.
import type { QueryClient } from '@tanstack/react-query'
import api from '@/lib/api'
import { bucketOf, bucketsOf, type PeriodInterval } from '@/lib/period-bar'
import type { PeriodWindow } from '@/lib/report-period'

export const PAYOUT_KINDS = [
  'dividend', 'interest_on_equity', 'yield', 'interest', 'reimbursement', 'fraction', 'other',
] as const
export type PayoutKind = (typeof PAYOUT_KINDS)[number]
export type PayoutSource = 'manual' | 'b3' | 'inter_us' | 'bank'
export type DuplicateChoice = 'keep_manual' | 'replace_manual' | 'keep_both'

/** Decimal amounts arrive as strings. */
export interface Payout {
  id: string
  user_id: string
  date: string
  kind: PayoutKind
  code: string
  name: string
  asset_class: string
  asset_id: string | null
  is_held: boolean
  /** What was received, after `tax`, in `currency`. */
  amount: string
  tax: string
  /** The statement gives it before income tax, so less reached the account. */
  before_tax: boolean
  currency: string
  amount_primary: string | null
  quantity: string | null
  unit_amount: string | null
  institution: string | null
  notes: string | null
  source: PayoutSource
  /** The wallets of the holdings it counts in, by name; empty when it counts in none. */
  wallets?: string[]
}

export interface PayoutPerson {
  user_id: string
  name: string
}

export interface Payouts {
  primary_currency: string
  people: PayoutPerson[]
  items: Payout[]
  /** Bank credits the statement seems to contradict; they count nowhere yet (ADR F0052). */
  to_review: Payout[]
  /** Also in `items`: not known to be of the holding here or of units kept apart (ADR F0061). */
  to_place: Payout[]
}

/** One person's holding of one asset, and what it pays (ADR F0013). What is
 * null is not known; a holding that pays nothing has zeros. */
export interface PayoutAsset {
  asset_id: string
  user_id: string
  code: string
  name: string
  asset_class: string
  currency: string
  /** Every wallet the holding is in, by name. */
  wallets?: string[]
  /** Null for what is not traded on an exchange, like a CDB. */
  units: string | null
  value_primary: string | null
  /** Per unit and before tax, by ex-date. */
  last_dividend: string | null
  last_ex_date: string | null
  /** The day the record has it received; null until that statement is imported. */
  last_paid_on: string | null
  /** The month is read by the last dividend, not by the year's average. */
  is_monthly: boolean
  monthly_income: string | null
  monthly_income_primary: string | null
  yield_on_cost_pct: string | null
  yield_pct: string | null
  yield_12m_pct: string | null
  received: string | null
  received_primary: string | null
  before_tax: boolean
  /** The payouts `received` adds up, newest first. */
  payout_ids: string[]
  received_partial: boolean
}

export interface PayoutAssets {
  primary_currency: string
  people: PayoutPerson[]
  items: PayoutAsset[]
}

export interface PayoutInput {
  asset_id: string | null
  code: string | null
  user_id: string
  date: string
  kind: PayoutKind
  amount: number
  tax: number
  currency: string
  notes: string | null
}

export interface PayoutPreview {
  files: {
    name: string
    source: PayoutSource | null
    error: 'unknown_format' | 'unreadable' | 'no_period' | 'total_mismatch' | 'too_large' | null
    first: string | null
    last: string | null
    payouts: number
  }[]
  new_count: number
  existing_count: number
  totals: { currency: string; amount: string }[]
  unread: { kind: string; count: number; total: string }[]
  duplicates: { payout_id: string; code: string; date: string; amount: string; currency: string }[]
  year_gaps: { year: number; missing: string; currency: string }[]
}

export interface PayoutImport {
  import_id: string
  user_id: string
  source: PayoutSource
  imported_on: string
  first: string
  last: string
  count: number
}

export async function fetchPayouts(collectionId: string | null): Promise<Payouts> {
  return (await api.get('/payouts', { params: collectionId ? { collection_id: collectionId } : {} })).data
}

export async function fetchPayoutAssets(collectionId: string | null): Promise<PayoutAssets> {
  return (await api.get('/payouts/assets', { params: collectionId ? { collection_id: collectionId } : {} })).data
}

export async function savePayout(id: string | null, payout: PayoutInput): Promise<Payout> {
  return (await (id ? api.put(`/payouts/${id}`, payout) : api.post('/payouts', payout))).data
}

export async function deletePayout(id: string): Promise<void> {
  await api.delete(`/payouts/${id}`)
}

/** Count a bank credit that was waiting for an answer. */
export async function confirmPayout(id: string): Promise<void> {
  await api.post(`/payouts/${id}/confirm`)
}

/** Say whether an imported payout is of the holding here or of units kept apart. */
export async function placePayout(id: string, inHolding: boolean): Promise<void> {
  await api.post(`/payouts/${id}/place`, { in_holding: inHolding })
}

function upload(userId: string, files: File[]): FormData {
  const form = new FormData()
  form.append('user_id', userId)
  for (const file of files) form.append('files', file)
  return form
}

export async function previewPayoutImport(userId: string, files: File[]): Promise<PayoutPreview> {
  return (await api.post('/payouts/import/preview', upload(userId, files))).data
}

export async function importPayouts(
  userId: string, files: File[], duplicates: DuplicateChoice,
): Promise<{ created: number; existing: number }> {
  const form = upload(userId, files)
  form.append('duplicates', duplicates)
  return (await api.post('/payouts/import', form)).data
}

export async function fetchPayoutImports(): Promise<PayoutImport[]> {
  return (await api.get('/payouts/imports')).data
}

export async function undoPayoutImport(id: string): Promise<void> {
  await api.delete(`/payouts/imports/${id}`)
}

// --- Filters and totals ------------------------------------------------------

export interface PayoutFilter {
  search: string
  /** Several values of one kind add up; the kinds narrow each other. */
  person: string[]
  /** By name, as on the stock market page; `NO_WALLET` for what is in none. */
  wallet: string[]
  assetClass: string[]
  currency: string[]
  kind: string[]
}

export const NO_PAYOUT_FILTER: PayoutFilter = {
  search: '', person: [], wallet: [], assetClass: [], currency: [], kind: [],
}

export const NO_WALLET = ''

export const walletsOf = (item: { wallets?: string[] }): string[] =>
  (item.wallets?.length ? item.wallets : [NO_WALLET])

/** Both tabs share the filter. An asset has no kind, so that one passes it by. */
type Filterable = Pick<Payout, 'user_id' | 'asset_class' | 'currency' | 'code' | 'name' | 'wallets'> & { kind?: PayoutKind }

/** A choice no payout has any more (the last one was deleted) filters nothing. */
export function currentPayoutFilter(items: Filterable[], filter: PayoutFilter): PayoutFilter {
  const keep = (chosen: string[], of: (item: Filterable) => string | undefined) =>
    chosen.filter((value) => items.some((item) => of(item) === value))
  return {
    search: filter.search,
    person: keep(filter.person, (item) => item.user_id),
    wallet: filter.wallet.filter((name) => items.some((item) => walletsOf(item).includes(name))),
    assetClass: keep(filter.assetClass, (item) => item.asset_class),
    currency: keep(filter.currency, (item) => item.currency),
    kind: keep(filter.kind, (item) => item.kind),
  }
}

const fold = (text: string) => text.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase()

export function filterPayouts<T extends Filterable>(items: T[], filter: PayoutFilter): T[] {
  const search = fold(filter.search.trim())
  return items.filter((item) =>
    (filter.person.length === 0 || filter.person.includes(item.user_id))
    && (filter.wallet.length === 0 || walletsOf(item).some((name) => filter.wallet.includes(name)))
    && (filter.assetClass.length === 0 || filter.assetClass.includes(item.asset_class))
    && (filter.currency.length === 0 || filter.currency.includes(item.currency))
    && (filter.kind.length === 0 || (item.kind != null && filter.kind.includes(item.kind)))
    && (!search || fold(`${item.code} ${item.name}`).includes(search)))
}

export const monthOf = (item: { date: string }) => item.date.slice(0, 7)

export function payoutsBetween(items: Payout[], { from, to }: PeriodWindow): Payout[] {
  return items.filter((item) => item.date >= from && item.date <= to)
}

/** The oldest payout's day; null when there is none. */
export function firstPayoutDay(items: Payout[]): string | null {
  return items.reduce<string | null>((first, item) => (first === null || item.date < first ? item.date : first), null)
}

/** In cents, so a long list adds up exactly. A row with no known rate counts as nothing. */
export function payoutTotal(items: Payout[]): number {
  return items.reduce((sum, item) => sum + Math.round(Number(item.amount_primary ?? 0) * 100), 0) / 100
}

/** What one asset paid, in the primary currency. */
export interface AssetReceived {
  key: string
  value: number
}

/** By the asset's code, largest first. A row with no known rate has no part in it. */
export function receivedByAsset(items: Payout[]): AssetReceived[] {
  const cents = new Map<string, number>()
  for (const item of items) {
    const amount = Math.round(Number(item.amount_primary ?? 0) * 100)
    if (amount !== 0) cents.set(item.code, (cents.get(item.code) ?? 0) + amount)
  }
  return [...cents]
    .map(([key, amount]) => ({ key, value: amount / 100 }))
    .sort((a, b) => b.value - a.value || a.key.localeCompare(b.key))
}

export interface PayoutBucket extends PeriodWindow {
  total: number
  assets: AssetReceived[]
}

/** The window's days, weeks, months or years, the ones that paid nothing included. */
export function payoutBuckets(items: Payout[], window: PeriodWindow, interval: PeriodInterval): PayoutBucket[] {
  const groups = new Map<string, Payout[]>()
  for (const item of payoutsBetween(items, window)) {
    const { from } = bucketOf(item.date, interval)
    groups.set(from, [...(groups.get(from) ?? []), item])
  }
  return bucketsOf(window, interval).map((bucket) => {
    const rows = groups.get(bucket.from) ?? []
    return { ...bucket, total: payoutTotal(rows), assets: receivedByAsset(rows) }
  })
}

/** In the order the rows come, which is newest first. */
export function groupByMonth(items: Payout[]): { month: string; items: Payout[] }[] {
  const groups = new Map<string, Payout[]>()
  for (const item of items) {
    const group = groups.get(monthOf(item))
    if (group) group.push(item)
    else groups.set(monthOf(item), [item])
  }
  return [...groups].map(([month, rows]) => ({ month, items: rows }))
}

const NEAR_DAYS = 5

/** The payout a doubtful one looks like: of the same asset and kind, at most five days away. */
export function nearestPayout(item: Payout, others: Payout[]): Payout | null {
  const away = (other: Payout) => Math.abs(Date.parse(other.date) - Date.parse(item.date)) / 86_400_000
  return others
    .filter((other) => other.id !== item.id && other.user_id === item.user_id && other.code === item.code
      && other.kind === item.kind && away(other) <= NEAR_DAYS)
    .sort((a, b) => away(a) - away(b))[0] ?? null
}

/** "HGLG11 - A FUND" without the code it starts with. */
export function payoutName(item: Pick<Payout, 'code' | 'name'>): string | null {
  const name = item.name.startsWith(`${item.code} - `) ? item.name.slice(item.code.length + 3) : item.name
  return name === item.code ? null : name
}

// --- What each asset pays ------------------------------------------------------

export interface PayoutAssetTotals {
  /** The year's dividends over today's value, of the holdings where both are known. */
  yield12m: number | null
  /** Some holding has no dividends known, or no rate, and is missing from a sum. */
  partial: boolean
}

/** In the primary currency. */
export function payoutAssetTotals(items: PayoutAsset[]): PayoutAssetTotals {
  let value = 0
  let year = 0
  for (const item of items) {
    if (item.yield_12m_pct == null || item.value_primary == null) continue
    value += Number(item.value_primary)
    year += Number(item.value_primary) * Number(item.yield_12m_pct)
  }
  return {
    yield12m: value > 0 ? year / value : null,
    partial: items.some((item) => item.received_partial || (item.units != null && item.monthly_income_primary == null)),
  }
}

export interface IncomeShare {
  key: string
  value: number
  share: number
}

/** A month's income in the primary currency, largest first. What brings in
 * nothing, or is not known, has no part in it. */
export function incomeBy(items: PayoutAsset[], keyOf: (item: PayoutAsset) => string): IncomeShare[] {
  const cents = new Map<string, number>()
  for (const item of items) {
    const amount = Math.round(Number(item.monthly_income_primary ?? 0) * 100)
    if (amount > 0) cents.set(keyOf(item), (cents.get(keyOf(item)) ?? 0) + amount)
  }
  const total = [...cents.values()].reduce((sum, amount) => sum + amount, 0)
  return [...cents]
    .map(([key, amount]) => ({ key, value: amount / 100, share: (amount / total) * 100 }))
    .sort((a, b) => b.value - a.value || a.key.localeCompare(b.key))
}

export type PayoutAssetSortKey =
  | 'asset' | 'lastDividend' | 'perMonth' | 'yieldOnCost' | 'yieldNow' | 'yield12' | 'received'
export interface PayoutAssetSort { key: PayoutAssetSortKey; direction: 'asc' | 'desc' }

/** The assets that bring in the most come first. */
export const FIRST_ASSET_SORT: PayoutAssetSort = { key: 'perMonth', direction: 'desc' }

export function nextAssetSort(current: PayoutAssetSort, key: PayoutAssetSortKey): PayoutAssetSort {
  if (current.key === key) return { key, direction: current.direction === 'asc' ? 'desc' : 'asc' }
  return { key, direction: key === 'asset' ? 'asc' : 'desc' }
}

const SORTED_BY: Record<Exclude<PayoutAssetSortKey, 'asset'>, (item: PayoutAsset) => string | null> = {
  // By day: dividends per unit of different assets say nothing side by side.
  lastDividend: (item) => item.last_ex_date && String(Date.parse(item.last_ex_date)),
  perMonth: (item) => item.monthly_income_primary,
  yieldOnCost: (item) => item.yield_on_cost_pct,
  yieldNow: (item) => item.yield_pct,
  yield12: (item) => item.yield_12m_pct,
  received: (item) => item.received_primary,
}

/** What is not known stays at the bottom either way; ties go by code. */
export function sortPayoutAssets(items: PayoutAsset[], { key, direction }: PayoutAssetSort): PayoutAsset[] {
  const sign = direction === 'asc' ? 1 : -1
  const byCode = (a: PayoutAsset, b: PayoutAsset) => a.code.localeCompare(b.code)
  if (key === 'asset') return [...items].sort((a, b) => sign * byCode(a, b))
  const of = SORTED_BY[key]
  return [...items].sort((a, b) => {
    const [first, second] = [of(a), of(b)]
    if (first == null || second == null) return Number(first == null) - Number(second == null) || byCode(a, b)
    return sign * (Number(first) - Number(second)) || byCode(a, b)
  })
}

/** After a payout changed: its own pages, and the holdings' returns it counts in (ADR F0051). */
export function invalidatePayoutQueries(queryClient: QueryClient) {
  for (const key of ['payouts', 'asset-incomes', 'assets', 'asset-performance', 'stock-market', 'investments']) {
    void queryClient.invalidateQueries({ queryKey: [key] })
  }
}
