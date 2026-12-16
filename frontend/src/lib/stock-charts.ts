// What the charts of the stock market page draw (ADR F0009): the holdings the
// filters leave on screen, added up by type, broker or asset.
import { displayTicker, toNumber, type StockPosition } from '@/lib/stock-market'

export type StockGroupKey = 'type' | 'wallet' | 'asset'
export type ProfitUnit = 'amount' | 'percent'
export interface StockChartView { group: StockGroupKey; unit: ProfitUnit }

/** Slices with a colour of their own; the rest are added up in one. */
export const SLICE_LIMIT = 7

export interface StockGroup {
  /** The type, the broker's name ('' with none) or the ticker. */
  key: string
  value: number
  /** Null when no holding of the group has a known cost. */
  invested: number | null
  profit: number | null
  profitPct: number | null
}

export interface StockGroups {
  currency: string
  /** Largest value first. */
  groups: StockGroup[]
  /** Some holding has no cost, price or exchange rate and is missing from a sum. */
  partial: boolean
}

/** Holdings all in one currency are added up in it; mixed ones in the primary. */
export function chartCurrency(positions: StockPosition[], primary: string): string {
  const currencies = new Set(positions.map((position) => position.currency))
  return currencies.size === 1 ? [...currencies][0] : primary
}

function groupKey(position: StockPosition, by: StockGroupKey): string {
  if (by === 'type') return position.type
  if (by === 'wallet') return position.wallet_name ?? ''
  return displayTicker(position.ticker)
}

/** One asset held at two brokers is one group by asset. */
export function groupStocks(positions: StockPosition[], by: StockGroupKey, primary: string): StockGroups {
  const currency = chartCurrency(positions, primary)
  const sums = new Map<string, { value: number; invested: number; profit: number; costs: number }>()
  let partial = false
  for (const position of positions) {
    const own = position.currency === currency
    const value = toNumber(own ? position.value : position.value_primary)
    const invested = toNumber(own ? position.invested : position.invested_primary)
    if (value == null || invested == null) partial = true
    // With no value there is nothing to draw, and its cost alone would read as a loss.
    if (value == null) continue
    const key = groupKey(position, by)
    const sum = sums.get(key) ?? { value: 0, invested: 0, profit: 0, costs: 0 }
    sum.value += value
    if (invested != null) {
      sum.invested += invested
      sum.profit += value - invested
      sum.costs += 1
    }
    sums.set(key, sum)
  }
  const groups = [...sums].map(([key, { value, invested, profit, costs }]) => ({
    key,
    value,
    invested: costs > 0 ? invested : null,
    profit: costs > 0 ? profit : null,
    profitPct: invested > 0 ? (profit / invested) * 100 : null,
  }))
  return { currency, groups: groups.sort((a, b) => b.value - a.value || a.key.localeCompare(b.key)), partial }
}

export interface StockSlice {
  /** Null for the slice that adds up the small ones. */
  key: string | null
  /** How many groups it holds. */
  count: number
  value: number
  share: number
  /** Share of the cost, among the holdings with a known one. */
  investedShare: number | null
}

export function allocationSlices(groups: StockGroup[]): StockSlice[] {
  const held = groups.filter((group) => group.value > 0)
  const value = held.reduce((sum, group) => sum + group.value, 0)
  const invested = held.reduce((sum, group) => sum + (group.invested ?? 0), 0)
  const sliceOf = (key: string | null, members: StockGroup[]): StockSlice => {
    const own = members.reduce((sum, group) => sum + group.value, 0)
    const costs = members.filter((group) => group.invested != null)
    return {
      key,
      count: members.length,
      value: own,
      share: (own / value) * 100,
      investedShare: costs.length > 0 && invested > 0
        ? (costs.reduce((sum, group) => sum + group.invested!, 0) / invested) * 100
        : null,
    }
  }
  const rest = held.slice(SLICE_LIMIT)
  return [
    ...held.slice(0, SLICE_LIMIT).map((group) => sliceOf(group.key, [group])),
    // A single leftover keeps its name.
    ...(rest.length > 0 ? [sliceOf(rest.length === 1 ? rest[0].key : null, rest)] : []),
  ]
}

/**
 * The colour slot of each slice. The largest groups of the whole portfolio hold
 * theirs under any filter, so filtering does not repaint what stays on screen;
 * a group only a filter brings up takes a free one. Unfiltered, the slots run by
 * size, which puts the colours side by side in the order they were checked in.
 */
export function sliceSlots(all: StockGroup[], slices: StockSlice[]): Map<string, number> {
  const fixed = all.slice(0, SLICE_LIMIT).map((group) => group.key)
  const named = slices.slice(0, SLICE_LIMIT).flatMap((slice) => (slice.key == null ? [] : [slice.key]))
  const slots = new Map(named.filter((key) => fixed.includes(key)).map((key) => [key, fixed.indexOf(key)]))
  const taken = new Set(slots.values())
  const free = Array.from({ length: SLICE_LIMIT }, (_, slot) => slot).filter((slot) => !taken.has(slot))
  for (const key of named) if (!slots.has(key)) slots.set(key, free.shift()!)
  return slots
}

export interface ProfitBar extends StockGroup {
  amount: number
  /** Where the bar starts and how long it is, in percent of the track. */
  start: number
  size: number
}

/** Biggest gain to biggest loss, on one scale that always holds zero. */
export function profitBars(groups: StockGroup[], unit: ProfitUnit): { bars: ProfitBar[]; zero: number } {
  const rows = groups
    .map((group) => ({ ...group, amount: unit === 'amount' ? group.profit : group.profitPct }))
    .filter((row): row is StockGroup & { amount: number } => row.amount != null)
    .sort((a, b) => b.amount - a.amount || a.key.localeCompare(b.key))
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
