// The dates behind `components/period-bar.tsx`: a preset, a year or picked dates,
// stepped back by its own length as the reports' range bar does. Unlike there,
// "1Y" is twelve calendar months, this one included, and not thirteen.
import { monthRange, shiftMonth } from '@/lib/month-utils'
import { addDaysIso, alignedSpanMonths, daysBetween, periodWindow, type PeriodWindow } from '@/lib/report-period'

export const PERIOD_PRESETS = ['this_month', 'last_month', '6m', 'ytd', '1y', '2y'] as const
export const INTERVALS = ['daily', 'weekly', 'monthly', 'yearly'] as const
export type PeriodInterval = (typeof INTERVALS)[number]

export interface Period {
  key: (typeof PERIOD_PRESETS)[number] | 'year' | 'custom' | 'all'
  /** The dates of a year or of a custom period; empty for the others. */
  from: string
  to: string
  /** How many of its own lengths it was stepped back; 0 or less. */
  offset: number
  /** How a chart of the period groups its days. */
  interval: PeriodInterval
}

/** The whole period, before it is cut at today. */
function fullWindow(period: Omit<Period, 'interval'>, today: string, first: string): PeriodWindow {
  const month = today.slice(0, 7)
  const last = (months: number) => ({
    from: monthRange(shiftMonth(month, 1 - months)).from, to: monthRange(month).to,
  })
  const base = {
    this_month: last(1),
    last_month: monthRange(shiftMonth(month, -1)),
    '6m': last(6),
    ytd: { from: `${today.slice(0, 4)}-01-01`, to: `${today.slice(0, 4)}-12-31` },
    '1y': last(12),
    '2y': last(24),
    year: { from: period.from, to: period.to },
    custom: { from: period.from, to: period.to },
    all: { from: first, to: today },
  }[period.key]
  return periodWindow({ kind: 'custom' }, today, period.offset, base) ?? base
}

/** First and last day of the period. `first` is the oldest day there is data for. */
export function windowOf(period: Omit<Period, 'interval'>, today: string, first = today): PeriodWindow {
  const { from, to } = fullWindow(period, today, first)
  return { from, to: to > today ? today : to }
}

/** The grouping that draws neither one lone bar nor hundreds. */
function suitedInterval({ from, to }: PeriodWindow): PeriodInterval {
  const days = daysBetween(from, to)
  if (days <= 62) return 'daily'
  return days <= 731 ? 'monthly' : 'yearly'
}

export function pickPeriod(
  key: Period['key'], today: string, first = today, dates: PeriodWindow = { from: '', to: '' },
): Period {
  const period = { key, ...dates, offset: 0 }
  return { ...period, interval: suitedInterval(fullWindow(period, today, first)) }
}

/** The month or the year a window is, or null when it is neither. A window cut
 * at today still counts as the month or the year it is in. */
export function wholeSpan(window: PeriodWindow, today: string): 'month' | 'year' | null {
  const { from } = window
  const to = window.to === today ? monthRange(today.slice(0, 7)).to : window.to
  const months = alignedSpanMonths({ from, to })
  if (months === 1) return 'month'
  if (!from.endsWith('-01-01') || from.slice(0, 4) !== to.slice(0, 4)) return null
  return months === 12 || window.to === today ? 'year' : null
}

/** First and last day of the group `day` falls in. Weeks start on Monday. */
export function bucketOf(day: string, interval: PeriodInterval): PeriodWindow {
  if (interval === 'daily') return { from: day, to: day }
  if (interval === 'monthly') return monthRange(day.slice(0, 7))
  if (interval === 'yearly') return { from: `${day.slice(0, 4)}-01-01`, to: `${day.slice(0, 4)}-12-31` }
  const from = addDaysIso(day, -((new Date(`${day}T00:00:00`).getDay() + 6) % 7))
  return { from, to: addDaysIso(from, 6) }
}

/** Every group of the window, the empty ones included. */
export function bucketsOf({ from, to }: PeriodWindow, interval: PeriodInterval): PeriodWindow[] {
  const buckets: PeriodWindow[] = []
  for (let day = from; day <= to; day = addDaysIso(buckets[buckets.length - 1].to, 1)) {
    buckets.push(bucketOf(day, interval))
  }
  return buckets
}
