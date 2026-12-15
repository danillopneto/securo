import { describe, expect, it } from 'vitest'

import { forgetCachedFallback } from '@/lib/default-language'

function storage(items: Record<string, string>): Storage {
  const map = new Map(Object.entries(items))
  return {
    getItem: (key: string) => map.get(key) ?? null,
    removeItem: (key: string) => void map.delete(key),
  } as Storage
}

describe('forgetCachedFallback', () => {
  it('forgets an English nobody picked when the instance has another language', () => {
    const store = storage({ i18nextLng: 'en' })
    forgetCachedFallback('pt-BR', store)
    expect(store.getItem('i18nextLng')).toBeNull()
  })

  it.each([
    ['picked here', 'pt-BR', { i18nextLng: 'en', language_chosen: '1' }],
    ['taken from the account', 'pt-BR', { i18nextLng: 'en', language_from_account: 'en' }],
    ['another language', 'pt-BR', { i18nextLng: 'es' }],
    ['an instance in English', 'en', { i18nextLng: 'en' }],
  ])('keeps it: %s', (_name, language, items) => {
    const store = storage(items as Record<string, string>)
    forgetCachedFallback(language, store)
    expect(store.getItem('i18nextLng')).toBe(items.i18nextLng)
  })
})
