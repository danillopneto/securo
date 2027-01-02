// The stock market page (ADR F0009). Kept in its own file, types and request
// included, so the fork's page stays out of the shared `api.ts` and
// `types/index.ts`.
import api from '@/lib/api'
import { ltrAmount } from '@/lib/format'
import type { AssetTransaction } from '@/types'

/** Decimal amounts arrive as strings. */
export interface StockPosition {
  asset_id: string
  name: string
  ticker: string
  /** Where it trades; none for an exchange whose days are not known. */
  exchange?: ExchangeKey | null
  type: string
  logo_url: string | null
  group_id: string | null
  wallet_name: string | null
  currency: string
  units: string
  average_price: string | null
  /** Typed by the person on the assets page, not worked out from trades. */
  average_price_entered?: boolean
  price: string | null
  day_change_pct: string | null
  /** What the units held moved by since the previous close, and the same in the primary currency. */
  day_change?: string | null
  day_change_primary?: string | null
  /** Its last price is from an earlier session than the latest one, so today's move is zero (ADR F0066). */
  outside_session?: boolean
  /** The same since the last close before this week, month and year, units bought since then from the price paid. */
  week_change_primary?: string | null
  month_change_primary?: string | null
  year_change_primary?: string | null
  /** What it paid in the same periods (ADR F0062): "0.00" when nothing is recorded, null with no exchange rate. */
  week_payouts_primary?: string | null
  month_payouts_primary?: string | null
  year_payouts_primary?: string | null
  price_date: string | null
  quoted_at: string | null
  /** No quote could be read: `price` is the one saved on the asset. */
  is_saved_price: boolean
  /** The bank stopped showing it with no proof of a sale (ADR 0106): `price` is the last known one. */
  unconfirmed_withdrawal?: boolean
  invested: string | null
  value: string | null
  profit: string | null
  profit_pct: string | null
  invested_primary: string | null
  value_primary: string | null
  value_usd: string | null
  /** What it has paid so far (ADR F0014): "0.00" when nothing is recorded, null with no exchange rate. */
  payouts?: string | null
  payouts_primary?: string | null
}

/** What the filters and the charts read of a holding. The investments report
 * (ADR F0011) shares both, with holdings that have no ticker and have a class. */
export type HoldingLike = Pick<StockPosition,
  'name' | 'type' | 'wallet_name' | 'currency' | 'invested' | 'value' | 'invested_primary' | 'value_primary'
  | 'payouts' | 'payouts_primary'
> & Partial<Pick<StockPosition, 'day_change' | 'day_change_primary' | 'outside_session'>> & { ticker: string | null; asset_class?: string }

export type ExchangeKey = 'b3' | 'new_york'

/** Today on an exchange the holdings trade on (ADR F0065). */
export interface ExchangeDay {
  exchange: ExchangeKey
  is_open: boolean
  /** The next day it trades, when closed today. */
  next_session: string | null
}

export interface StockMarket {
  primary_currency: string
  positions: StockPosition[]
  exchanges?: ExchangeDay[]
  /** Null in a workspace kept in dollars, or with no quote. */
}

export async function fetchStockMarket(): Promise<StockMarket> {
  const { data } = await api.get('/stock-market')
  return data
}

export function toNumber(value: string | null | undefined): number | null {
  return value == null ? null : Number(value)
}

/** "SUZB3.SA" reads as SUZB3, the code B3 itself uses. */
export function displayTicker(ticker: string): string {
  return ticker.replace(/\.SA$/i, '')
}

export function toneOf(value: number | null): string | undefined {
  if (!value) return undefined
  return value > 0 ? 'text-emerald-700 dark:text-emerald-400' : 'text-rose-700 dark:text-rose-400'
}

export function formatPercent(value: number | null, locale: string): string {
  if (value == null) return '—'
  return ltrAmount(new Intl.NumberFormat(locale, {
    style: 'percent', minimumFractionDigits: 2, maximumFractionDigits: 2, signDisplay: 'exceptZero',
  }).format(value / 100))
}

export interface StockTotals {
  invested: number
  value: number
  profit: number
  investedUsd: number
  valueUsd: number
  profitUsd: number
  profitPct: number | null
  payouts: number
  /** Profit plus payouts of the holdings with a known cost. */
  withPayouts: number
  withPayoutsUsd: number
  withPayoutsPct: number | null
  upside: number | null
  /** Some holding has no cost, price or exchange rate and is missing from a sum. */
  partial: boolean
}

/** Profit in the primary currency, cost and value both at today's exchange
 * rate: the currency's own move since the purchase is not in it. */
export function profitInPrimary(position: StockPosition): number | null {
  const invested = toNumber(position.invested_primary)
  const value = toNumber(position.value_primary)
  return invested == null || value == null ? null : value - invested
}

/** What was paid for the holding in dollars, at today's exchange rate. */
export function investedInUsd(position: StockPosition): number | null {
  if (position.currency === 'USD') return toNumber(position.invested)
  const invested = toNumber(position.invested_primary)
  const value = toNumber(position.value_primary)
  const usd = toNumber(position.value_usd)
  return invested == null || !value || usd == null ? null : invested * (usd / value)
}

export function profitInUsd(position: StockPosition): number | null {
  const invested = investedInUsd(position)
  const usd = toNumber(position.value_usd)
  return invested == null || usd == null ? null : usd - invested
}

/** The average price less what the holding paid per unit held today, in its own
 * currency; null when it paid nothing. Below zero, it has paid back its cost. */
export function adjustedAveragePrice(position: StockPosition): number | null {
  const average = toNumber(position.average_price)
  const payouts = toNumber(position.payouts)
  const units = Number(position.units)
  return average == null || !payouts || !units ? null : average - payouts / units
}

/** Profit and payouts together, in the primary currency. */
export function withPayoutsInPrimary(position: StockPosition): number | null {
  const profit = profitInPrimary(position)
  const payouts = toNumber(position.payouts_primary)
  return profit == null || payouts == null ? null : profit + payouts
}

/** Profit and payouts together in dollars, at today's exchange rate. */
export function withPayoutsInUsd(position: StockPosition): number | null {
  const profit = profitInUsd(position)
  const payouts = toNumber(position.payouts)
  if (profit == null || payouts == null) return null
  if (position.currency === 'USD') return profit + payouts
  const value = toNumber(position.value)
  return value ? profit + payouts * (Number(position.value_usd) / value) : null
}

/** Profit and payouts together, in percent of the cost. */
export function withPayoutsPct(position: StockPosition): number | null {
  const invested = toNumber(position.invested)
  const profit = toNumber(position.profit)
  const payouts = toNumber(position.payouts)
  return !invested || profit == null || payouts == null ? null : ((profit + payouts) / invested) * 100
}

/** How far the price has to rise to be worth the cost again, in percent of
 * today's price; null when it already is. A 50% fall takes a 100% rise. */
export function upsideToCost(invested: number | null, value: number | null): number | null {
  return invested == null || value == null || value <= 0 || value >= invested ? null : (invested / value - 1) * 100
}

/** Sums in the primary currency. Profit only counts holdings with a known cost. */
export function stockTotals(positions: StockPosition[]): StockTotals {
  const totals = {
    invested: 0, value: 0, profit: 0, investedUsd: 0, valueUsd: 0, profitUsd: 0,
    payouts: 0, withPayouts: 0, withPayoutsUsd: 0, partial: false,
  }
  let cost = 0
  for (const position of positions) {
    const invested = toNumber(position.invested_primary)
    const value = toNumber(position.value_primary)
    const usd = toNumber(position.value_usd)
    if (invested == null || value == null || usd == null) totals.partial = true
    totals.invested += invested ?? 0
    totals.value += value ?? 0
    totals.valueUsd += usd ?? 0
    totals.investedUsd += investedInUsd(position) ?? 0
    totals.profitUsd += profitInUsd(position) ?? 0
    const payouts = toNumber(position.payouts_primary)
    if (payouts == null) totals.partial = true
    totals.payouts += payouts ?? 0
    const profit = profitInPrimary(position)
    if (invested != null && profit != null) {
      totals.profit += profit
      totals.withPayouts += profit + (payouts ?? 0)
      totals.withPayoutsUsd += withPayoutsInUsd(position) ?? profitInUsd(position) ?? 0
      cost += invested
    }
  }
  return {
    ...totals,
    profitPct: cost > 0 ? (totals.profit / cost) * 100 : null,
    withPayoutsPct: cost > 0 ? (totals.withPayouts / cost) * 100 : null,
    upside: upsideToCost(cost, cost + totals.profit),
  }
}

/** What a result is counted from: the previous close, or the last one before the week, month or year. */
export type ResultPeriod = 'day' | 'week' | 'month' | 'year'

export interface ResultTotals {
  /** In the primary currency. */
  amount: number
  /** Against what the holdings were worth at the start, or cost since. */
  pct: number | null
  /** What the same holdings paid in the period. Null when it can't be told, and for the day, which has none. */
  payouts: number | null
  /** The amount with those payouts, and its percentage. */
  withPayouts: number | null
  withPayoutsPct: number | null
  up: number
  down: number
  /** The latest trading day among the quotes: before the market opens, the previous one. */
  date: string | null
  /** Holdings missing from the sum: no quote, no price at the start or no exchange rate. */
  missing: number
  /** Holdings left out of the day because they did not trade in the latest session (ADR F0066). */
  outsideSession: number
  /** No holding has a result to add up. */
  empty: boolean
}

/** The period's result of the holdings on screen, in the primary currency.
 * The day's is of one session only. */
export function resultTotals(positions: StockPosition[], period: ResultPeriod): ResultTotals {
  let amount = 0
  let before = 0
  let payouts: number | null = period === 'day' ? null : 0
  let up = 0
  let down = 0
  let counted = 0
  let missing = 0
  let outsideSession = 0
  let date: string | null = null
  for (const position of positions) {
    const change = toNumber(position[`${period}_change_primary`])
    const value = toNumber(position.value_primary)
    if (change == null || value == null) {
      missing += 1
      continue
    }
    if (period === 'day' && position.outside_session) {
      outsideSession += 1
      continue
    }
    counted += 1
    amount += change
    before += value - change
    if (period !== 'day') {
      const paid = toNumber(position[`${period}_payouts_primary`])
      payouts = payouts == null || paid == null ? null : payouts + paid
    }
    if (change > 0) up += 1
    else if (change < 0) down += 1
    if (position.price_date && (date == null || position.price_date > date)) date = position.price_date
  }
  // With only holdings that did not trade, nothing moved.
  const still = counted === 0 && outsideSession > 0
  const share = (part: number) => (still ? 0 : before > 0 ? (part / before) * 100 : null)
  const withPayouts = payouts == null ? null : amount + payouts
  return {
    amount, pct: share(amount), payouts, withPayouts, withPayoutsPct: withPayouts == null ? null : share(withPayouts),
    up, down, date, missing, outsideSession, empty: counted === 0 && !still,
  }
}

/** Its exchange has no trading today and no price came from today (ADR F0073). */
export function isClosedToday(position: StockPosition, exchanges: ExchangeDay[], today: string): boolean {
  return !tradedOn(position, today) && exchanges.some((day) => day.exchange === position.exchange && !day.is_open)
}

function tradedOn(position: StockPosition, today: string): boolean {
  return position.price_date != null && position.price_date >= today
}

/** The holding as the Today column counts it: still until it has a price from
 * today. On an exchange whose days are not known, its last session stands. */
export function asToday(position: StockPosition, exchanges: ExchangeDay[], today: string): StockPosition {
  const known = exchanges.some((day) => day.exchange === position.exchange)
  if (!known || tradedOn(position, today)) return position
  // Before the exchange opens, a holding with no quote still has nothing to show.
  const still = (change: string | null | undefined) =>
    change == null && !isClosedToday(position, exchanges, today) ? null : '0.00'
  return {
    ...position,
    day_change_pct: still(position.day_change_pct),
    day_change: still(position.day_change),
    day_change_primary: still(position.day_change_primary),
    outside_session: true,
  }
}

export type StockFilterKey = 'class' | 'type' | 'wallet' | 'currency'

/** Several values of one kind add up ("stock or ETF"); the kinds narrow each other. */
export type StockFilter = Record<StockFilterKey, string[]> & { search: string }

export const NO_STOCK_FILTER: StockFilter = { search: '', class: [], type: [], wallet: [], currency: [] }

const FILTER_FIELDS = { class: 'asset_class', type: 'type', wallet: 'wallet_name', currency: 'currency' } as const
const FILTER_KEYS = Object.keys(FILTER_FIELDS) as StockFilterKey[]

export function isStockFiltering(filter: StockFilter): boolean {
  return !!filter.search.trim() || FILTER_KEYS.some((key) => filter[key].length > 0)
}

/** The values a filter can take, each once. A wallet goes by its name, so
 * two wallets of one name are one choice. */
export function stockFilterOptions(positions: HoldingLike[], key: StockFilterKey): string[] {
  const values = positions.map((position) => position[FILTER_FIELDS[key]])
  return [...new Set(values.filter((value): value is string => !!value))]
}

/** A choice no holding has any more (the last one was sold) filters nothing. */
export function currentStockFilter(positions: HoldingLike[], filter: StockFilter): StockFilter {
  const keep = (key: StockFilterKey) => {
    const options = stockFilterOptions(positions, key)
    return filter[key].filter((value) => options.includes(value))
  }
  return {
    search: filter.search, class: keep('class'), type: keep('type'), wallet: keep('wallet'), currency: keep('currency'),
  }
}

/** Text without case or accents, so "itau" finds "Itaú". */
function plain(text: string): string {
  return text.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase()
}

export function filterStocks<T extends HoldingLike>(positions: T[], filter: StockFilter): T[] {
  const search = plain(filter.search.trim())
  return positions.filter((position) =>
    (!search || plain(`${displayTicker(position.ticker ?? '')} ${position.name}`).includes(search))
    && FILTER_KEYS.every((key) => {
      const value = position[FILTER_FIELDS[key]]
      return filter[key].length === 0 || (value != null && filter[key].includes(value))
    }))
}

/** When the oldest quote on the page was read, leaving saved prices out. */
export function oldestQuote(positions: StockPosition[]): string | null {
  const times = positions
    .filter((p) => !p.is_saved_price && p.quoted_at)
    .map((p) => p.quoted_at as string)
  return times.length ? times.reduce((a, b) => (Date.parse(a) <= Date.parse(b) ? a : b)) : null
}

export type StockSortKey =
  | 'asset' | 'units' | 'price' | 'dayChange'
  | 'invested' | 'value' | 'profit' | 'profitPct' | 'withPayouts' | 'upside'
export type StockSort = { key: StockSortKey; direction: 'asc' | 'desc' } | null

/** First direction, the opposite, then the order of the assets page. */
export function nextStockSort(current: StockSort, key: StockSortKey): StockSort {
  const first = key === 'asset' ? 'asc' : 'desc'
  if (current?.key !== key) return { key, direction: first }
  if (current.direction === first) return { key, direction: first === 'asc' ? 'desc' : 'asc' }
  return null
}

function sortValue(position: StockPosition, key: StockSortKey): string | number | null {
  // Amounts of holdings in different currencies only compare once converted.
  const value = toNumber(position.value)
  const primary = toNumber(position.value_primary)
  const rate = value && primary != null ? primary / value : null
  const converted = (amount: string | null) =>
    amount == null || rate == null ? null : Number(amount) * rate
  switch (key) {
    case 'asset': return displayTicker(position.ticker)
    case 'units': return toNumber(position.units)
    case 'price': return converted(position.price)
    case 'dayChange': return toNumber(position.day_change_pct)
    case 'invested': return toNumber(position.invested_primary)
    case 'value': return primary
    case 'profit': return profitInPrimary(position)
    case 'profitPct': return toNumber(position.profit_pct)
    // The column is empty for a holding that paid nothing.
    case 'withPayouts': return toNumber(position.payouts) ? withPayoutsInPrimary(position) : null
    case 'upside': return upsideToCost(toNumber(position.invested), toNumber(position.value))
  }
}

/** Rows with no value stay at the bottom in both directions; ties keep their order. */
export function sortStocks(positions: StockPosition[], sort: StockSort, locale: string): StockPosition[] {
  if (!sort) return positions
  const direction = sort.direction === 'asc' ? 1 : -1
  const collator = new Intl.Collator(locale, { sensitivity: 'base', numeric: true })
  return positions
    .map((position) => ({ position, value: sortValue(position, sort.key) }))
    .sort((a, b) => {
      if (a.value == null || b.value == null) {
        return Number(a.value == null) - Number(b.value == null)
      }
      return direction * (typeof a.value === 'string'
        ? collator.compare(a.value, String(b.value))
        : a.value - Number(b.value))
    })
    .map(({ position }) => position)
}

/**
 * How far the price moved since one purchase, in percent. The purchase's own
 * price is brought to today's units by every split after it; a split on the
 * purchase's day came first, as the ledger replays it.
 */
export function changeSincePurchase(
  purchase: AssetTransaction, ledger: AssetTransaction[], price: number | null,
): number | null {
  if (purchase.kind !== 'buy' || price == null || !(purchase.price > 0)) return null
  const paid = ledger
    .filter((tx) => tx.kind === 'split' && tx.date > purchase.date && tx.old_units && tx.new_units)
    .reduce((unit, tx) => (unit * tx.old_units!) / tx.new_units!, purchase.price)
  return (price / paid - 1) * 100
}
