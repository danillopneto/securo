import { describe, expect, it } from 'vitest'
import { isBankScheduled } from './bank-scheduled'

const today = '2026-12-21'

describe('isBankScheduled', () => {
  it('is a synced pending row dated after today', () => {
    expect(isBankScheduled({ source: 'sync', status: 'pending', date: '2026-12-28' }, today)).toBe(true)
  })

  it('is not a pending row dated today or before: the bank is processing it', () => {
    expect(isBankScheduled({ source: 'sync', status: 'pending', date: today }, today)).toBe(false)
    expect(isBankScheduled({ source: 'sync', status: 'pending', date: '2026-12-20' }, today)).toBe(false)
  })

  it('is not a posted row, nor a manual pending one', () => {
    expect(isBankScheduled({ source: 'sync', status: 'posted', date: '2026-12-28' }, today)).toBe(false)
    expect(isBankScheduled({ source: 'manual', status: 'pending', date: '2026-12-28' }, today)).toBe(false)
  })
})
