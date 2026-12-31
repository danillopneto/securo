// What the charts of the stock market page draw (ADR F0009): the holdings the
// filters leave on screen, added up by type, broker or asset.
import { displayTicker, toNumber, type HoldingLike } from '@/lib/stock-market'

export type StockGroupKey = 'class' | 'type' | 'wallet' | 'asset'
export type ProfitUnit = 'amount' | 'percent'
/** Profit alone, or with what the holdings paid (ADR F0014). */
export type ProfitMeasure = 'profit' | 'withPayouts'
export interface StockChartView { group: StockGroupKey; unit: ProfitUnit; measure: ProfitMeasure }

/**
 * One colour per slice, largest first: Securo's own series colours, reordered,
 * then others picked to be as far as possible from the ones before. Each stays
 * apart from the next for colour-blind readers too (the series' own order sets
 * pink beside green), and shows on the light and the dark card. Adding or moving
 * one means checking its neighbours again. They are values and not the theme's
 * tokens: a theme fills in some of those with a colour another one already has,
 * and two assets would share it.
 */
export const SLICE_COLORS = [
  '#6366F1', '#F97316', '#0EA5E9', '#EC4899', '#F59E0B', '#8B5CF6', '#10B981',
  '#5C522A', '#932180', '#E59FF6', '#0E509D', '#9E7067', '#6CD11F', '#058D1D',
  '#CE9D98', '#A91322', '#1680A0', '#6B28C4', '#E22B07', '#9C80C1', '#9BA022',
  '#DB69F5', '#5AC8CD', '#BE3BBD', '#5E496B', '#629B98', '#A94268', '#ACBE74',
  '#057558', '#7E53AD', '#766E1C', '#FD6A7A', '#94B4F5', '#BF7101', '#F676C6',
  '#02B827', '#1D52DE', '#056513', '#7C6C92', '#C89758',
]

/** Past the last colour, slices share one grey. */
const SLICE_LIMIT = SLICE_COLORS.length

export interface StockGroup {
  /** The class, the type, the broker's name ('' with none), or the ticker or name. */
  key: string
  value: number
  /** Null when no holding of the group has a known cost. */
  invested: number | null
  profit: number | null
  profitPct: number | null
  /** What the holdings with a known cost paid; null when none has one. */
  payouts: number | null
}

export interface StockGroups {
  currency: string
  /** Largest value first. */
  groups: StockGroup[]
  /** Some holding has no cost, price or exchange rate and is missing from a sum. */
  partial: boolean
}

/** Holdings all in one currency are added up in it; mixed ones in the primary. */
export function chartCurrency(positions: HoldingLike[], primary: string): string {
  const currencies = new Set(positions.map((position) => position.currency))
  return currencies.size === 1 ? [...currencies][0] : primary
}

function groupKey(position: HoldingLike, by: StockGroupKey): string {
  if (by === 'class') return position.asset_class ?? ''
  if (by === 'type') return position.type
  if (by === 'wallet') return position.wallet_name ?? ''
  return position.ticker ? displayTicker(position.ticker) : position.name
}

/** One asset held at two brokers is one group by asset; with no ticker, the name says which it is. */
export function groupStocks(positions: HoldingLike[], by: StockGroupKey, primary: string): StockGroups {
  const currency = chartCurrency(positions, primary)
  const sums = new Map<string, { value: number; invested: number; profit: number; payouts: number; costs: number }>()
  let partial = false
  for (const position of positions) {
    const own = position.currency === currency
    const value = toNumber(own ? position.value : position.value_primary)
    const invested = toNumber(own ? position.invested : position.invested_primary)
    const payouts = toNumber(own ? position.payouts : position.payouts_primary)
    if (value == null || invested == null || payouts == null) partial = true
    // With no value there is nothing to draw, and its cost alone would read as a loss.
    if (value == null) continue
    const key = groupKey(position, by)
    const sum = sums.get(key) ?? { value: 0, invested: 0, profit: 0, payouts: 0, costs: 0 }
    sum.value += value
    if (invested != null) {
      sum.invested += invested
      sum.profit += value - invested
      sum.payouts += payouts ?? 0
      sum.costs += 1
    }
    sums.set(key, sum)
  }
  const groups = [...sums].map(([key, { value, invested, profit, payouts, costs }]) => ({
    key,
    value,
    invested: costs > 0 ? invested : null,
    profit: costs > 0 ? profit : null,
    profitPct: invested > 0 ? (profit / invested) * 100 : null,
    payouts: costs > 0 ? payouts : null,
  }))
  return { currency, groups: groups.sort((a, b) => b.value - a.value || a.key.localeCompare(b.key)), partial }
}

export interface StockSlice {
  key: string
  value: number
  share: number
  /** Share of the cost, among the holdings with a known one. */
  investedShare: number | null
}

/** Every group gets its slice, however small: nothing is added up as "other". */
export function allocationSlices(groups: StockGroup[]): StockSlice[] {
  const held = groups.filter((group) => group.value > 0)
  const value = held.reduce((sum, group) => sum + group.value, 0)
  const invested = held.reduce((sum, group) => sum + (group.invested ?? 0), 0)
  return held.map((group) => ({
    key: group.key,
    value: group.value,
    share: (group.value / value) * 100,
    investedShare: group.invested != null && invested > 0 ? (group.invested / invested) * 100 : null,
  }))
}

/**
 * The colour slot of the largest slices. The largest groups of the whole portfolio hold
 * theirs under any filter, so filtering does not repaint what stays on screen;
 * a group only a filter brings up takes a free one. Unfiltered, the slots run by
 * size, which puts the colours side by side in the order they were checked in.
 */
export function sliceSlots(all: { key: string }[], slices: { key: string }[]): Map<string, number> {
  const fixed = all.slice(0, SLICE_LIMIT).map((group) => group.key)
  const named = slices.slice(0, SLICE_LIMIT).map((slice) => slice.key)
  const slots = new Map(named.filter((key) => fixed.includes(key)).map((key) => [key, fixed.indexOf(key)]))
  const taken = new Set(slots.values())
  const free = Array.from({ length: SLICE_LIMIT }, (_, slot) => slot).filter((slot) => !taken.has(slot))
  for (const key of named) if (!slots.has(key)) slots.set(key, free.shift()!)
  return slots
}

/** A slice's colour, by the slots above; the shared grey when it has none. */
export function sliceColor(slots: Map<string, number>, key: string): string {
  const slot = slots.get(key)
  return slot == null ? 'var(--chart-muted)' : SLICE_COLORS[slot]
}

function earned(group: StockGroup, unit: ProfitUnit, measure: ProfitMeasure): number | null {
  if (measure === 'profit') return unit === 'amount' ? group.profit : group.profitPct
  if (group.profit == null) return null
  const amount = group.profit + (group.payouts ?? 0)
  if (unit === 'amount') return amount
  return group.invested ? (amount / group.invested) * 100 : null
}

export interface ProfitBar extends StockGroup {
  amount: number
  /** Where the bar starts and how long it is, in percent of the track. */
  start: number
  size: number
}

/** Biggest gain to biggest loss, on one scale that always holds zero. */
export function profitBars(groups: StockGroup[], unit: ProfitUnit, measure: ProfitMeasure = 'profit'): { bars: ProfitBar[]; zero: number } {
  return scaledBars(groups
    .map((group) => ({ ...group, amount: earned(group, unit, measure) }))
    .filter((row): row is StockGroup & { amount: number } => row.amount != null))
}

function scaledBars<T extends { key: string; amount: number }>(
  unsorted: T[],
): { bars: (T & { start: number; size: number })[]; zero: number } {
  const rows = [...unsorted].sort((a, b) => b.amount - a.amount || a.key.localeCompare(b.key))
  const low = Math.min(0, ...rows.map((row) => row.amount))
  const span = Math.max(0, ...rows.map((row) => row.amount)) - low || 1
  const at = (amount: number) => ((amount - low) / span) * 100
  return {
    zero: at(0),
    bars: rows.map((row) => ({
      ...row, start: at(Math.min(0, row.amount)), size: (Math.abs(row.amount) / span) * 100,
    })),
  }
}

export interface DayBar {
  key: string
  /** What the group moved by today, in the chart's currency. */
  amount: number
  /** Against what the group was worth at the previous close. */
  pct: number | null
  start: number
  size: number
}

/** What each group added to or took from today's result, biggest gain first.
 * Of the same session as that result (ADR F0066). */
export function dayBars(positions: HoldingLike[], by: StockGroupKey, primary: string): {
  currency: string; bars: DayBar[]; zero: number; partial: boolean
} {
  const currency = chartCurrency(positions, primary)
  const sums = new Map<string, { amount: number; before: number }>()
  let partial = false
  for (const position of positions.filter((held) => !held.outside_session)) {
    const own = position.currency === currency
    const change = toNumber(own ? position.day_change : position.day_change_primary)
    const value = toNumber(own ? position.value : position.value_primary)
    if (change == null || value == null) {
      partial = true
      continue
    }
    const key = groupKey(position, by)
    const sum = sums.get(key) ?? { amount: 0, before: 0 }
    sum.amount += change
    sum.before += value - change
    sums.set(key, sum)
  }
  const { bars, zero } = scaledBars([...sums].map(([key, { amount, before }]) => ({
    key, amount, pct: before > 0 ? (amount / before) * 100 : null,
  })))
  return { currency, bars, zero, partial }
}
