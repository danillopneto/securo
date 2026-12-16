// The reports' range bar as a component of its own: presets, picked dates, a
// year, stepping through periods and how the chart groups them. A copy of its
// markup, so that shared page stays as upstream has it.
import { useState, type ComponentProps } from 'react'
import { CalendarDays, ChevronLeft, ChevronRight } from 'lucide-react'
import { useTranslation } from 'react-i18next'

import { DateRangePicker } from '@/components/ui/date-range-picker'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Hint } from '@/components/ui/tooltip'
import { monthRange, shiftMonth } from '@/lib/month-utils'
import { INTERVALS, PERIOD_PRESETS, pickPeriod, type Period, type PeriodInterval } from '@/lib/period-bar'
import { cn } from '@/lib/utils'

const PRESET_TEXT: Record<(typeof PERIOD_PRESETS)[number], { label: string; hint?: string }> = {
  this_month: { label: 'reports.rangeThisMonth' },
  last_month: { label: 'reports.rangeLastMonth' },
  '6m': { label: 'reports.range6m', hint: 'reports.rangeHintLast6m' },
  ytd: { label: 'reports.rangeYtd', hint: 'reports.rangeHintYtd' },
  '1y': { label: 'reports.range1y', hint: 'reports.rangeHintLast12m' },
  '2y': { label: 'reports.range2y', hint: 'reports.rangeHintLast24m' },
}
const INTERVAL_TEXT: Record<PeriodInterval, { label: string; hint: string }> = {
  daily: { label: 'reports.intervalDaily', hint: 'reports.intervalHintDaily' },
  weekly: { label: 'reports.intervalWeekly', hint: 'reports.intervalHintWeekly' },
  monthly: { label: 'reports.intervalMonthly', hint: 'reports.intervalHintMonthly' },
  yearly: { label: 'reports.intervalYearly', hint: 'reports.intervalHintYearly' },
}
const MAX_YEARS = 10
const GROUP = 'flex items-center rounded-lg border border-border bg-card'

/** Passes everything on, so a tooltip or a popover can use it as its trigger. */
function Segment({ active, className, ...props }: ComponentProps<'button'> & { active: boolean }) {
  return (
    <button
      type="button"
      {...props}
      className={cn(
        'shrink-0 cursor-pointer whitespace-nowrap px-3 py-1.5 text-xs font-semibold transition-colors',
        'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring',
        active ? 'bg-primary text-primary-foreground' : 'text-muted-foreground hover:bg-muted/50 hover:text-foreground',
        className,
      )}
    />
  )
}

export function PeriodBar({ period, onChange, label, today, first, allLabel }: {
  period: Period
  onChange: (period: Period) => void
  /** The period on screen, in words. */
  label: string
  today: string
  /** The oldest day there is data for: how far back the years go. */
  first: string
  allLabel: string
}) {
  const { t } = useTranslation()
  const [yearsOpen, setYearsOpen] = useState(false)
  const years: string[] = []
  for (let year = Number(today.slice(0, 4)); year >= Number(first.slice(0, 4)); year -= 1) years.push(String(year))
  const pickedYear = period.key === 'year' ? period.from.slice(0, 4) : null
  const yearText = pickedYear ?? (period.key === 'all' ? allLabel : t('reports.year'))
  const pickFromYears = (next: Period) => { onChange(next); setYearsOpen(false) }
  const isCustom = period.key === 'custom'
  const step = 'cursor-pointer px-2 py-1.5 text-muted-foreground transition-colors hover:bg-muted/50 hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring disabled:cursor-default disabled:opacity-40 disabled:hover:bg-transparent'

  return (
    <div className="flex flex-wrap items-center gap-2">
      {/* On a phone it scrolls inside itself instead of widening the page. */}
      <div className={cn(GROUP, 'min-w-0 max-w-full overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden')}>
        {PERIOD_PRESETS.map((key) => {
          const { label: text, hint } = PRESET_TEXT[key]
          const button = (
            <Segment key={key} active={period.key === key} aria-pressed={period.key === key} onClick={() => onChange(pickPeriod(key, today))}>
              {t(text)}
            </Segment>
          )
          return hint ? <Hint key={key} label={t(hint)}>{button}</Hint> : button
        })}
        <DateRangePicker
          variant="segment"
          active={isCustom}
          from={isCustom ? period.from : ''}
          to={isCustom ? period.to : ''}
          defaultFrom={monthRange(shiftMonth(today.slice(0, 7), -2)).from}
          defaultTo={today}
          disallowFuture
          maxRangeYears={MAX_YEARS}
          onChange={(from, to) => onChange(
            from && to ? pickPeriod('custom', today, first, { from, to }) : pickPeriod('this_month', today),
          )}
          label={t('reports.customRange')}
          placeholder={t('reports.pickCustomRange')}
        />
        {years.length > 1 && (
          <Popover open={yearsOpen} onOpenChange={setYearsOpen}>
            <Hint label={t('reports.yearPickerHelp')}>
              <PopoverTrigger asChild>
                <Segment
                  active={pickedYear !== null || period.key === 'all'}
                  aria-label={pickedYear ? `${t('reports.year')} ${pickedYear}` : yearText}
                >
                  <CalendarDays aria-hidden="true" className="me-1 inline h-3.5 w-3.5" />
                  {yearText}
                </Segment>
              </PopoverTrigger>
            </Hint>
            <PopoverContent align="start" className="w-auto p-1">
              <div className="max-h-64 overflow-y-auto">
                {years.map((year) => (
                  <Segment
                    key={year}
                    active={year === pickedYear}
                    className="block w-full rounded-sm text-start"
                    onClick={() => pickFromYears(pickPeriod('year', today, first, { from: `${year}-01-01`, to: `${year}-12-31` }))}
                  >
                    {year}
                  </Segment>
                ))}
                <Segment
                  active={period.key === 'all'}
                  className="block w-full rounded-sm text-start"
                  onClick={() => pickFromYears(pickPeriod('all', today, first))}
                >
                  {allLabel}
                </Segment>
              </div>
            </PopoverContent>
          </Popover>
        )}
      </div>
      <div className={cn(GROUP, 'overflow-hidden')}>
        <Hint label={t('reports.periodPrev')}>
          <button
            type="button"
            aria-label={t('reports.periodPrev')}
            disabled={period.key === 'all'}
            onClick={() => onChange({ ...period, offset: period.offset - 1 })}
            className={step}
          >
            <ChevronLeft aria-hidden="true" className="h-4 w-4 rtl:rotate-180" />
          </button>
        </Hint>
        <span aria-live="polite" className="min-w-32 px-1 text-center text-xs font-semibold tabular-nums">{label}</span>
        <Hint label={t('reports.periodNext')}>
          <button
            type="button"
            aria-label={t('reports.periodNext')}
            disabled={period.offset === 0}
            onClick={() => onChange({ ...period, offset: period.offset + 1 })}
            className={step}
          >
            <ChevronRight aria-hidden="true" className="h-4 w-4 rtl:rotate-180" />
          </button>
        </Hint>
      </div>
      <div className={cn(GROUP, 'overflow-hidden')}>
        {INTERVALS.map((interval) => (
          <Hint key={interval} label={t(INTERVAL_TEXT[interval].hint)}>
            <Segment
              active={period.interval === interval}
              aria-label={t(INTERVAL_TEXT[interval].hint)}
              aria-pressed={period.interval === interval}
              className="px-2.5"
              onClick={() => onChange({ ...period, interval })}
            >
              {t(INTERVAL_TEXT[interval].label)}
            </Segment>
          </Hint>
        ))}
      </div>
    </div>
  )
}
