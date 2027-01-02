// Supermarket prices in "Compare prices", and the shopping list (ADR F0072).
import api from '@/lib/api'

export type Unit = 'KG' | 'UN'

export interface MarketInfo {
  key: string
  name: string
  city: string
  prices_since: string | null
  last_collected_on: string | null
  collected_today: boolean
  flyers_not_read_yet: number
  still_collected: boolean
}

/** Decimal values arrive as strings. */
export interface MarketPrice {
  market: string
  market_name: string
  /** As this supermarket writes it. */
  name: string
  price: string
  normal_price: string | null
  currency: string
  unit: Unit
  per_measure: string | null
  measure: string | null
  club: boolean
  /** On offer today. Otherwise it is the last price seen. */
  current: boolean
  valid_until: string | null
  last_seen_on: string
  flyer_url: string | null
}

export interface MarketProduct {
  id: string
  name: string
  /** Today's first, the lowest first. */
  prices: MarketPrice[]
}

export interface SimilarProduct extends MarketProduct {
  /** Its name says everything that was asked. */
  exact: boolean
}

export interface Period {
  market: string
  market_name: string
  unit: Unit
  price: string
  club: boolean
  first_seen_on: string
  last_seen_on: string
  flyer_url: string | null
}

export interface Paid {
  date: string
  price: string
  currency: string
  description: string
  shop: string
}

export interface MarketProductDetail extends MarketProduct {
  listed: boolean
  /** Oldest first. */
  periods: Period[]
  paid: Paid[]
}

export interface MarketOverview {
  markets: MarketInfo[]
  ending_today: MarketProduct[]
  ending_total: number
}

const BASE = '/supermarket-prices'
export const MARKET_PRICES_KEY = 'supermarket-prices'
export const SHOPPING_LIST_PATH = '/price-compare/list'

export const marketPricesApi = {
  overview: async (): Promise<MarketOverview> => (await api.get(BASE)).data,
  search: async (q: string): Promise<{ products: MarketProduct[]; total: number }> =>
    (await api.get(`${BASE}/search`, { params: { q } })).data,
  similar: async (q: string): Promise<SimilarProduct[]> => (await api.get(`${BASE}/similar`, { params: { q } })).data,
  product: async (id: string): Promise<MarketProductDetail> => (await api.get(`${BASE}/products/${id}`)).data,
  list: async (): Promise<MarketProduct[]> => (await api.get(`${BASE}/list`)).data,
  suggestions: async (): Promise<MarketProduct[]> => (await api.get(`${BASE}/list/suggestions`)).data,
  setListed: async ({ id, listed }: { id: string; listed: boolean }): Promise<void> => {
    if (listed) await api.put(`${BASE}/list/${id}`)
    else await api.delete(`${BASE}/list/${id}`)
  },
}

// --- Colours -------------------------------------------------------------------

/** Puts the supermarkets' colours within reach of `marketColor`. Chosen to be
 * told apart by people who are colour-blind, on the card of each theme. */
export const MARKET_COLORS = [
  '[--market-0:#4F46E5] [--market-1:#D97706] [--market-2:#14A39A] [--market-3:#9D174D]',
  'dark:[--market-0:#6366F1] dark:[--market-1:#D97706] dark:[--market-2:#10B0A0] dark:[--market-3:#E11D74]',
].join(' ')

const PLACES = ['cerrado', 'costa', 'dia_a_dia', 'tatico']

/** A supermarket keeps its colour whichever others are on screen. */
export function marketColor(key: string): string {
  const place = PLACES.indexOf(key)
  return place < 0 ? 'var(--muted-foreground)' : `var(--market-${place})`
}

// --- Prices --------------------------------------------------------------------

/** Today's lowest, or else the last price seen. Never null: a product has a price. */
export function leadingPrice(product: MarketProduct): MarketPrice {
  const today = product.prices.filter((price) => price.current)
  return today[0] ?? [...product.prices].sort((a, b) => b.last_seen_on.localeCompare(a.last_seen_on))[0]
}

/** What to show of each supermarket: its offers of today, or else only the last
 * price it had, whatever names it gave the product. */
export function shownPrices(product: MarketProduct): MarketPrice[] {
  const last = new Map<string, string>()
  for (const price of product.prices) {
    const day = price.current ? 'today' : price.last_seen_on
    if (day > (last.get(price.market) ?? '')) last.set(price.market, day)
  }
  return product.prices.filter((price) => last.get(price.market) === (price.current ? 'today' : price.last_seen_on))
}

/** In cents, so sums and differences are exact. */
export const cents = (amount: string) => Math.round(Number(amount) * 100)

export type Verdict =
  | { kind: 'none' }
  | { kind: 'lowest' | 'here'; best: MarketPrice }
  | { kind: 'cheaper'; best: MarketPrice; saves: number }

/** Where it is worth buying, from today's offers of the product asked about.
 * `tag` is what the shop the person is in asks, and `at` which one it is. */
export function judge(products: SimilarProduct[], tag: number | null, at: string | null): Verdict {
  const offers = products.filter((product) => product.exact)
    .flatMap((product) => product.prices)
    .filter((price) => price.current && (tag === null || price.market !== at))
  // A kilo and a unit say nothing about each other.
  const units = new Set(offers.map((price) => price.unit))
  if (offers.length === 0 || units.size > 1) return { kind: 'none' }
  const best = offers.reduce((low, price) => (cents(price.price) < cents(low.price) ? price : low))
  if (tag === null) return { kind: 'lowest', best }
  const saves = Math.round(tag * 100) - cents(best.price)
  return saves > 0 ? { kind: 'cheaper', best, saves: saves / 100 } : { kind: 'here', best }
}

// --- History -------------------------------------------------------------------

export const HISTORY_RANGES = [
  { key: '1m', days: 30, label: 'stockMarket.range1m', hint: 'reports.rangeHint30d' },
  { key: '3m', days: 91, label: 'reports.range3m', hint: 'reports.rangeHintLast3m' },
  { key: '6m', days: 182, label: 'reports.range6m', hint: 'reports.rangeHintLast6m' },
  { key: '1y', days: 365, label: 'reports.range1y', hint: 'reports.rangeHintLast12m' },
  { key: 'max', days: null, label: 'stockMarket.rangeMax', hint: 'stockMarket.rangeMax' },
] as const
export type HistoryRange = (typeof HISTORY_RANGES)[number]['key']

const DAY_MS = 24 * 60 * 60 * 1000
const MOST_POINTS = 400
const dayOf = (iso: string) => Math.round(Date.parse(`${iso}T00:00:00Z`) / DAY_MS)
export const isoOf = (day: number) => new Date(day * DAY_MS).toISOString().slice(0, 10)

export interface SeenPrice {
  price: number
  /** The last day it was seen, when that is before the day of the point. */
  seenOn: string | null
}

export interface MarketSeries {
  market: string
  name: string
  /** One per day of the history; null before the first price known. */
  points: (SeenPrice | null)[]
  first: number
  last: number
  lowest: number
  average: number
  highest: number
}

export interface PriceHistory {
  /** ISO days, shared by every series. */
  days: string[]
  series: MarketSeries[]
  /** What was paid, by the index of its day. */
  paid: { index: number; paid: Paid }[]
}

/**
 * Each supermarket's price day by day. With no offer, the last price seen
 * stands, with the day it was seen. Of two names of one supermarket for the
 * same product, the lowest of the day counts.
 */
export function buildHistory(
  { periods, paid, prices }: Pick<MarketProductDetail, 'periods' | 'paid' | 'prices'>, range: HistoryRange, today: string,
): PriceHistory {
  // One chart has one unit: the one of the price that leads.
  const unit = prices[0]?.unit
  const shown = periods.filter((period) => period.unit === unit)
  if (shown.length === 0) return { days: [], series: [], paid: [] }
  const oldest = Math.min(...shown.map((period) => dayOf(period.first_seen_on)))
  const end = Math.max(dayOf(today), ...shown.map((period) => dayOf(period.last_seen_on)))
  const span = HISTORY_RANGES.find((item) => item.key === range)?.days
  const start = Math.min(Math.max(oldest, span ? end - span : oldest), end - 1)
  const step = Math.max(1, Math.ceil((end - start) / MOST_POINTS))
  const days: number[] = []
  for (let day = end; day >= start; day -= step) days.unshift(day)

  const series = [...new Map(shown.map((period) => [period.market, period.market_name]))].map(([market, name]) => {
    const own = shown.filter((period) => period.market === market)
      .map((period) => ({ from: dayOf(period.first_seen_on), to: dayOf(period.last_seen_on), price: Number(period.price) }))
    const points = days.map((day): SeenPrice | null => {
      const open = own.filter((period) => period.from <= day && day <= period.to)
      if (open.length) return { price: Math.min(...open.map((period) => period.price)), seenOn: null }
      const past = own.filter((period) => period.to < day)
      if (past.length === 0) return null
      const last = Math.max(...past.map((period) => period.to))
      return { price: Math.min(...past.filter((period) => period.to === last).map((period) => period.price)), seenOn: isoOf(last) }
    })
    const values = points.flatMap((point) => (point ? [point.price] : []))
    return {
      market, name, points, first: values[0], last: values[values.length - 1],
      lowest: Math.min(...values), highest: Math.max(...values),
      average: values.reduce((sum, value) => sum + value, 0) / values.length,
    }
  })
  return {
    days: days.map(isoOf),
    series,
    paid: paid.map((one) => ({ index: Math.round((dayOf(one.date) - days[0]) / step), paid: one }))
      .filter(({ index }) => index >= 0 && index < days.length),
  }
}

// --- The shopping list -----------------------------------------------------------

export interface ListGroup {
  market: string
  name: string
  items: { product: MarketProduct; price: MarketPrice }[]
  total: number
  /** With one supermarket only: what it has no offer of today. */
  missing: MarketProduct[]
}

export interface ListPlan {
  groups: ListGroup[]
  /** On offer nowhere today. */
  none: MarketProduct[]
}

/** The list split by where each product is cheapest today, or whole in each
 * supermarket, the one with the most of it first. */
export function planList(products: MarketProduct[], mode: 'cheapest' | 'single'): ListPlan {
  const offers = (product: MarketProduct) => product.prices.filter((price) => price.current)
  const none = products.filter((product) => offers(product).length === 0)
  const wanted = products.filter((product) => offers(product).length > 0)
  const groups = new Map<string, ListGroup>()
  for (const product of wanted) {
    const seen = new Set<string>()
    // Lowest first, so the first of a supermarket is its lowest.
    for (const price of mode === 'cheapest' ? offers(product).slice(0, 1) : offers(product)) {
      if (seen.has(price.market)) continue
      seen.add(price.market)
      const group = groups.get(price.market)
        ?? { market: price.market, name: price.market_name, items: [], total: 0, missing: [] }
      group.items.push({ product, price })
      groups.set(price.market, group)
    }
  }
  const all = [...groups.values()].map((group) => ({
    ...group,
    total: group.items.reduce((sum, item) => sum + cents(item.price.price), 0) / 100,
    missing: mode === 'single' ? wanted.filter((product) => !group.items.some((item) => item.product.id === product.id)) : [],
  }))
  all.sort((a, b) => b.items.length - a.items.length || a.total - b.total || a.name.localeCompare(b.name))
  return { groups: all, none }
}
