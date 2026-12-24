import type { Agent } from '@/lib/api'

/** The questions an agent offers in an empty chat (ADR F0041). The limits
 * mirror `backend/app/agents/schemas/starter_questions.py`. */
export const STARTER_QUESTIONS_KEY = 'starter_questions'
export const MAX_STARTER_QUESTIONS = 5
export const MAX_STARTER_QUESTION_LENGTH = 200
const GENERAL_QUESTIONS_SHOWN = 3

/** The agent's own questions, or none. `extra` is free-form, so anything
 * that is not a question is left out. */
export function ownQuestions(agent: Pick<Agent, 'extra'>): string[] {
  const raw = agent.extra?.[STARTER_QUESTIONS_KEY]
  if (!Array.isArray(raw)) return []
  return raw.filter((q): q is string => typeof q === 'string' && q.trim() !== '').slice(0, MAX_STARTER_QUESTIONS)
}

/** One question per line, as typed in the agent's form. */
export function parseQuestions(text: string): string[] {
  return [...new Set(text.split('\n').map((line) => line.trim()).filter(Boolean))]
}

export function questionsFit(questions: string[]): boolean {
  return questions.length <= MAX_STARTER_QUESTIONS && questions.every((q) => q.length <= MAX_STARTER_QUESTION_LENGTH)
}

/** `extra` with these questions, its other keys kept: saving an agent
 * replaces the whole object. */
export function withQuestions(extra: Agent['extra'] | undefined, questions: string[]): Agent['extra'] {
  const rest = { ...extra }
  delete rest[STARTER_QUESTIONS_KEY]
  return questions.length > 0 ? { ...rest, [STARTER_QUESTIONS_KEY]: questions } : rest
}

/** What an empty chat offers: the agent's own questions, else a slice of the
 * general pool. The slice starts at an offset taken from the agent's id, so
 * it differs between agents and stays put across renders. */
export function chatQuestions(agent: Pick<Agent, 'id' | 'extra'>, pool: string[]): string[] {
  const own = ownQuestions(agent)
  if (own.length > 0) return own
  if (pool.length === 0) return []
  let hash = 0
  for (let i = 0; i < agent.id.length; i++) {
    hash = (hash * 31 + agent.id.charCodeAt(i)) | 0
  }
  const start = Math.abs(hash) % pool.length
  return Array.from({ length: Math.min(GENERAL_QUESTIONS_SHOWN, pool.length) }, (_, i) => pool[(start + i) % pool.length])
}
