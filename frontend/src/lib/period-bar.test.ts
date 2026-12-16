import { describe, expect, it } from 'vitest'

import { bucketOf, bucketsOf, pickPeriod, wholeSpan, windowOf } from '@/lib/period-bar'

const TODAY = '2026-03-16'
const at = (key: Parameters<typeof pickPeriod>[0], offset = 0, dates?: { from: string; to: string }) =>
  windowOf({ ...pickPeriod(key, TODAY, '2024-02-05', dates), offset }, TODAY, '2024-02-05')

describe('period bar', () => {
  it('knows the dates of each period, and cuts them at today', () => {
    expect(at('this_month')).toEqual({ from: '2026-03-01', to: TODAY })
    expect(at('last_month')).toEqual({ from: '2026-02-01', to: '2026-02-28' })
    expect(at('6m')).toEqual({ from: '2025-10-01', to: TODAY })
    expect(at('ytd')).toEqual({ from: '2026-01-01', to: TODAY })
    expect(at('1y')).toEqual({ from: '2025-04-01', to: TODAY })
    expect(at('all')).toEqual({ from: '2024-02-05', to: TODAY })
    expect(at('year', 0, { from: '2025-01-01', to: '2025-12-31' })).toEqual({ from: '2025-01-01', to: '2025-12-31' })
  })

  it('steps back by its own length, with no gap nor overlap', () => {
    expect(at('this_month', -1)).toEqual({ from: '2026-02-01', to: '2026-02-28' })
    expect(at('this_month', -3)).toEqual({ from: '2025-12-01', to: '2025-12-31' })
    expect(at('6m', -1)).toEqual({ from: '2025-04-01', to: '2025-09-30' })
    expect(at('ytd', -1)).toEqual({ from: '2025-01-01', to: '2025-12-31' })
    expect(at('1y', -1)).toEqual({ from: '2024-04-01', to: '2025-03-31' })
  })

  it('groups a chart by what suits the length', () => {
    expect(pickPeriod('this_month', TODAY).interval).toBe('daily')
    expect(pickPeriod('6m', TODAY).interval).toBe('monthly')
    expect(pickPeriod('2y', TODAY).interval).toBe('monthly')
    expect(pickPeriod('all', TODAY, '2019-01-01').interval).toBe('yearly')
  })

  it('tells a month and a year from other dates', () => {
    expect(wholeSpan({ from: '2026-03-01', to: TODAY }, TODAY)).toBe('month')
    expect(wholeSpan({ from: '2026-02-01', to: '2026-02-28' }, TODAY)).toBe('month')
    expect(wholeSpan({ from: '2025-01-01', to: '2025-12-31' }, TODAY)).toBe('year')
    expect(wholeSpan({ from: '2026-01-01', to: TODAY }, TODAY)).toBe('year')
    expect(wholeSpan({ from: '2025-10-01', to: TODAY }, TODAY)).toBeNull()
    expect(wholeSpan({ from: '2026-02-02', to: '2026-02-28' }, TODAY)).toBeNull()
  })

  it('makes groups that cover every day once', () => {
    // A Sunday ends its week.
    expect(bucketOf('2026-03-15', 'weekly')).toEqual({ from: '2026-03-09', to: '2026-03-15' })
    expect(bucketsOf({ from: '2026-02-27', to: '2026-03-02' }, 'daily')).toHaveLength(4)
    expect(bucketsOf({ from: '2025-12-31', to: '2026-01-01' }, 'yearly').map(({ from }) => from)).toEqual(['2025-01-01', '2026-01-01'])
  })
})
