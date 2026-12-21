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

/** The cards beside today's result, in this order. */
export const CARD_KEYS = ['ibovespa', 'ifix', 'sp500'] as const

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
    if (!part || change == null || value == null) continue
    const sum = sums.get(part) ?? { change: 0, before: 0 }
    sum.change += change
    sum.before += value - change
    sums.set(part, sum)
  }
  return COMPARED.flatMap(({ key, index }) => {
    const sum = sums.get(key)
    const theirs = toNumber(items.find((item) => item.key === index)?.day_change_pct ?? null)
    if (!sum || sum.before <= 0 || theirs == null) return []
    return [{ key, index, mine: (sum.change / sum.before) * 100, theirs }]
  })
}
