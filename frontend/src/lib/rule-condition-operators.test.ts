import { describe, expect, it } from 'vitest'
import { conditionSummary, getOpsForField } from './rule-summary'

const ops = (field: string) => getOpsForField(field).map(o => o.value)
const t = (key: string) => key

describe('rule condition operators the engine supports', () => {
  it('offers "different from" for amount and date', () => {
    expect(ops('amount')).toContain('not_equals')
    expect(ops('date')).toContain('not_equals')
  })

  it('offers "is not" for type', () => {
    expect(ops('type')).toEqual(['equals', 'not_equals'])
  })

  it('reads an amount "different from" in the summary', () => {
    const summary = conditionSummary(
      [{ field: 'amount', op: 'not_equals', value: '-26.95' }],
      'and',
      t,
    )
    expect(summary).toBe('rules.fieldAmount ≠ "-26.95"')
  })

  it("compares a card's last digits as text and names it in the summary (ADR F0017)", () => {
    expect(ops('card_masked_number')).toEqual(
      ['contains', 'not_contains', 'equals', 'not_equals', 'starts_with', 'ends_with', 'regex'],
    )
    const summary = conditionSummary(
      [{ field: 'card_masked_number', op: 'equals', value: '6942' }],
      'and',
      t,
    )
    expect(summary).toBe('rules.fieldCardNumber rules.opEquals "6942"')
  })
})
