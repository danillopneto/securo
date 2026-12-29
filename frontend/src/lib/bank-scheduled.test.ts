import { describe, expect, it } from 'vitest'
import { isBankScheduled } from './bank-scheduled'

const today = '2026-12-21'
const row = { source: 'sync', status: 'pending', date: today }
const before = '2026-12-14T15:00:00Z'

describe('isBankScheduled', () => {
  it('is a synced pending row dated after today, on a card too', () => {
    expect(isBankScheduled({ ...row, date: '2026-12-28' }, 'checking', today)).toBe(true)
    expect(isBankScheduled({ ...row, date: '2026-12-28' }, 'credit_card', today)).toBe(true)
  })

  it('stays so on its day and after it when it arrived before that day', () => {
    expect(isBankScheduled({ ...row, created_at: before }, 'checking', today)).toBe(true)
    expect(isBankScheduled({ ...row, date: '2026-12-18', created_at: before }, 'checking', today)).toBe(true)
  })

  it('is not a pending row that arrived on its day or later: it already happened', () => {
    expect(isBankScheduled({ ...row, created_at: '2026-12-21T15:00:00Z' }, 'checking', today)).toBe(false)
    expect(isBankScheduled({ ...row, date: '2026-06-11', created_at: before }, 'checking', today)).toBe(false)
    expect(isBankScheduled(row, 'checking', today)).toBe(false)
  })

  it('is not a card purchase whose day came', () => {
    expect(isBankScheduled({ ...row, created_at: before }, 'credit_card', today)).toBe(false)
  })

  it('is not a posted row, nor a manual pending one', () => {
    expect(isBankScheduled({ ...row, status: 'posted', date: '2026-12-28', created_at: before }, 'checking', today)).toBe(false)
    expect(isBankScheduled({ ...row, source: 'manual', date: '2026-12-28', created_at: before }, 'checking', today)).toBe(false)
  })
})
