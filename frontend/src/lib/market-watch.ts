// Indices, currencies and a symbol's day on the stock market page (ADR F0021).
// Kept in its own file, types and requests included, like `stock-market.ts`.
import api from '@/lib/api'
import { ltrAmount } from '@/lib/format'
import { toNumber, type HoldingLike } from '@/lib/stock-market'

/** Decimal amounts arrive as strings. */
export interface MarketItem {
  /** A fixed name the page translates: "ibovespa", "usd", "btc"... */
  key: string
  kind: 'index' | 'currency'
  symbol: string
  /** What the price is in; none for an index, which is in points. */
  currency: string | null
  price: string | null
  day_change_pct: string | null
  /** An index with no trading in the latest session, so its change today is zero (ADR F0066). */
  outside_session?: boolean
  ytd_pct: string | null
  price_date: string | null
  quoted_at: string | null
}

export interface IntradayRead {
  symbol: string
  day: string | null
  previous_close: string | null
  points: { at: string; price: string }[]
}

export async function fetchMarket(): Promise<{ items: MarketItem[] }> {
  const { data } = await api.get('/stock-market/market')
  return data
}

export async function fetchIntraday(symbol: string): Promise<IntradayRead> {
  const { data } = await api.get('/stock-market/intraday', { params: { symbol } })
  return data
}

/** The translation key of an item's name. */
export function marketNameKey(key: string): string {
  return `stockMarket.market.${key}`
}

/** An index in points, a rate or bitcoin in its currency, in the reader's format. */
export function formatMarketPrice(item: Pick<MarketItem, 'kind' | 'currency' | 'key'>, value: number, locale: string): string {
  // A rate is read to four places; bitcoin and an index to two.
  const digits = item.kind === 'currency' && item.key !== 'btc' ? 4 : 2
  return ltrAmount(new Intl.NumberFormat(locale, {
    ...(item.currency ? { style: 'currency' as const, currency: item.currency } : {}),
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(value))
}

export type CompareKey = 'stocks' | 'reits' | 'us'

/** Which part of the portfolio each index is compared with. */
export const COMPARED: { key: CompareKey; index: string }[] = [
  { key: 'stocks', index: 'ibovespa' },
  { key: 'reits', index: 'ifix' },
  { key: 'us', index: 'sp500' },
]

function partOf(position: HoldingLike): CompareKey | null {
  if (position.currency === 'USD') return 'us'
  if (position.currency !== 'BRL') return null
  if (position.type === 'reit') return 'reits'
  // A BDR follows a foreign company, so the Ibovespa is not its measure.
  if (position.type === 'stock' || position.type === 'etf') return 'stocks'
  return null
}

export interface Comparison {
  key: CompareKey
  index: string
  /** The part's move today, against what it was worth at the previous close. */
  mine: number
  theirs: number
}

/**
 * Each part of the portfolio beside its index, today. A part is in its own
 * currency, so the exchange rate's move is not in it; one with nothing held,
 * or an index with no quote, is left out.
 */
export function compareWithIndices(positions: HoldingLike[], items: MarketItem[]): Comparison[] {
  const sums = new Map<CompareKey, { change: number; before: number }>()
  for (const position of positions) {
    const part = partOf(position)
    const change = toNumber(position.day_change ?? null)
    const value = toNumber(position.value)
    // Its move is not of the day the index's is (ADR F0066).
    if (!part || position.outside_session || change == null || value == null) continue
    const sum = sums.get(part) ?? { change: 0, before: 0 }
    sum.change += change
    sum.before += value - change
    sums.set(part, sum)
  }
  return COMPARED.flatMap(({ key, index }) => {
    const sum = sums.get(key)
    const theirs = toNumber(items.find((item) => item.key === index && !item.outside_session)?.day_change_pct ?? null)
    if (!sum || sum.before <= 0 || theirs == null) return []
    return [{ key, index, mine: (sum.change / sum.before) * 100, theirs }]
  })
}

/** How far back a symbol's chart goes (ADR F0028). `1d` is its last trading day. */
export const CHART_RANGES = ['1d', '5d', '1m', '6m', 'ytd', '1y', '5y', 'max'] as const
export type ChartRange = (typeof CHART_RANGES)[number]
/** A Treasury bond has one rate a day: no day to draw. */
export const RATE_RANGES = CHART_RANGES.filter((range) => range !== '1d')

export const RANGE_LABEL_KEYS: Record<ChartRange, string> = {
  '1d': 'stockMarket.range1d',
  '5d': 'stockMarket.range5d',
  '1m': 'stockMarket.range1m',
  '6m': 'reports.range6m',
  ytd: 'reports.rangeYtd',
  '1y': 'reports.range1y',
  '5y': 'reports.range5y',
  max: 'stockMarket.rangeMax',
}

export interface HistoryRead {
  symbol: string
  range: ChartRange
  /** From a day up, a point is at noon UTC of its date. */
  step: '30m' | '1d' | '1w' | '1mo' | null
  baseline: string | null
  baseline_on: string | null
  points: { at: string; price: string }[]
}

export async function fetchHistory(symbol: string, range: ChartRange): Promise<HistoryRead> {
  const { data } = await api.get('/stock-market/history', { params: { symbol, range } })
  return data
}

/** A Treasury bond on sale now. */
export interface TreasuryBond {
  symbol: string
  /** The Treasury's own name of it, the same in every language. */
  name: string
  maturity: string
  /** Paid on top of the rate; none for a fixed rate. */
  indexer: string | null
  rate: string
  /** In percentage points. */
  day_change: string | null
  /** The same, since the last rate of the year before. */
  ytd_change: string | null
  price: string
  priced_at: string
}

export async function fetchTreasury(): Promise<{ bonds: TreasuryBond[] }> {
  const { data } = await api.get('/stock-market/treasury')
  return data
}

/** A yearly rate in percent. A Selic bond's is read to three places in the
 * list; the daily history has two. */
export function formatRate(value: number, locale: string, maximumFractionDigits = 2): string {
  return ltrAmount(`${new Intl.NumberFormat(locale, { minimumFractionDigits: 2, maximumFractionDigits }).format(value)}%`)
}

/** What a bond pays: "IPCA + 7.32%", or the rate alone when it is fixed. */
export function formatBondRate(bond: Pick<TreasuryBond, 'indexer' | 'rate'>, locale: string): string {
  const rate = Number(bond.rate)
  if (!bond.indexer) return formatRate(rate, locale, 3)
  return ltrAmount(`${bond.indexer} ${rate < 0 ? '-' : '+'} ${formatRate(Math.abs(rate), locale, 3)}`)
}

/** A rate's direction, in colours that say neither gain nor loss: a bond's rate
 * going up is good for who buys and bad for who holds. */
export function rateToneOf(value: number | null): string | undefined {
  if (!value) return undefined
  return value > 0 ? 'text-blue-700 dark:text-blue-400' : 'text-orange-700 dark:text-orange-400'
}

/** A rate's move, signed, for the "p.p." text around it. */
export function formatPoints(value: number, locale: string): string {
  return ltrAmount(new Intl.NumberFormat(locale, {
    minimumFractionDigits: 2, maximumFractionDigits: 2, signDisplay: 'exceptZero',
  }).format(value))
}
