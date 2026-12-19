import { describe, expect, it } from 'vitest'

import { calendarFilterParams, calendarIsFiltered, type CalendarFilterState } from './calendar-filters'

const NONE: CalendarFilterState = {
  categoryIds: [],
  uncategorized: false,
  payeeId: '',
  groupId: '',
  type: '',
  status: '',
  unpaid: false,
  hideIgnored: false,
  flag: '',
  reimbursement: '',
  from: '',
  to: '',
  minAmount: '',
  maxAmount: '',
  search: '',
  tags: [],
}

describe('calendar filters', () => {
  it('sends nothing when no filter is set', () => {
    expect(Object.values(calendarFilterParams(NONE)).every((v) => v === undefined)).toBe(true)
    expect(calendarIsFiltered(NONE)).toBe(false)
  })

  it('writes the filters as the list does', () => {
    const params = calendarFilterParams({
      ...NONE,
      categoryIds: ['c1'],
      search: 'mercado',
      minAmount: '10',
      flag: 'overdue',
      tags: ['#casa'],
    })
    expect(params).toMatchObject({
      category_ids: ['c1'],
      q: 'mercado',
      min_amount: 10,
      flag_due: 'overdue',
      tags: ['#casa'],
    })
    expect(params.flagged).toBeUndefined()
  })

  it('does not call hiding ignored rows a filter', () => {
    expect(calendarFilterParams({ ...NONE, hideIgnored: true }).exclude_ignored).toBe(true)
    expect(calendarIsFiltered({ ...NONE, hideIgnored: true })).toBe(false)
    expect(calendarIsFiltered({ ...NONE, type: 'debit' })).toBe(true)
  })
})
