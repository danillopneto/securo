import { describe, expect, it } from 'vitest'
import { chatQuestions, ownQuestions, parseQuestions, questionsFit, withQuestions } from '@/lib/starter-questions'

const POOL = ['a', 'b', 'c', 'd', 'e']

describe('starter questions', () => {
  it("shows the agent's own questions, in order, instead of the general ones", () => {
    const agent = { id: 'x', extra: { starter_questions: ['second?', 'first?'] } }
    expect(chatQuestions(agent, POOL)).toEqual(['second?', 'first?'])
  })

  it('falls back to three general questions, the same on every render', () => {
    for (const extra of [{}, { starter_questions: [] }, { starter_questions: 'nope' }, { starter_questions: [' ', 3, null] }]) {
      const picks = chatQuestions({ id: 'agent-1', extra }, POOL)
      expect(picks).toHaveLength(3)
      expect(chatQuestions({ id: 'agent-1', extra }, POOL)).toEqual(picks)
    }
    expect(chatQuestions({ id: 'x', extra: {} }, [])).toEqual([])
  })

  it('survives an agent without extra', () => {
    expect(ownQuestions({ extra: undefined as unknown as Record<string, unknown> })).toEqual([])
  })

  it('reads one question per line, without blanks or repeats', () => {
    expect(parseQuestions('  one? \r\n\n two?\none?\n')).toEqual(['one?', 'two?'])
  })

  it('refuses too many or too long', () => {
    expect(questionsFit(POOL)).toBe(true)
    expect(questionsFit([...POOL, 'f'])).toBe(false)
    expect(questionsFit(['x'.repeat(200)])).toBe(true)
    expect(questionsFit(['x'.repeat(201)])).toBe(false)
  })

  it('keeps the other keys of extra, and drops its own when empty', () => {
    const extra = { other: 1, starter_questions: ['old?'] }
    expect(withQuestions(extra, ['new?'])).toEqual({ other: 1, starter_questions: ['new?'] })
    expect(withQuestions(extra, [])).toEqual({ other: 1 })
    expect(extra.starter_questions).toEqual(['old?'])
  })
})
