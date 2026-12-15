/** Set when the person picks a language in this browser. */
export const LANGUAGE_CHOSEN_KEY = 'language_chosen'
/** The language this browser last took from the account. */
export const LANGUAGE_FROM_ACCOUNT_KEY = 'language_from_account'
/** Where i18next keeps the language it last used (its detector's cache). */
export const I18N_CACHE_KEY = 'i18nextLng'

/**
 * Forget an English that i18next cached only because it was the fallback.
 *
 * An instance that sets APP_LANGUAGE later (ADR F0007) would otherwise stay in
 * English in every browser that had already opened it. A language picked here,
 * or taken from the account, is kept.
 */
export function forgetCachedFallback(defaultLanguage: string, storage: Storage): void {
  if (defaultLanguage === 'en' || storage.getItem(I18N_CACHE_KEY) !== 'en') return
  if (storage.getItem(LANGUAGE_CHOSEN_KEY) || storage.getItem(LANGUAGE_FROM_ACCOUNT_KEY)) return
  storage.removeItem(I18N_CACHE_KEY)
}
