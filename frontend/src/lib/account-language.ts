import { I18N_CACHE_KEY, LANGUAGE_CHOSEN_KEY, LANGUAGE_FROM_ACCOUNT_KEY } from '@/lib/default-language'
import { DEFAULT_LANGUAGE, resolveSupportedLang, type SupportedLang } from '@/lib/i18n'

export { LANGUAGE_CHOSEN_KEY, LANGUAGE_FROM_ACCOUNT_KEY }

export function markLanguageChosen(storage: Storage = localStorage) {
  storage.setItem(LANGUAGE_CHOSEN_KEY, '1')
}

export function markLanguageFromAccount(language: string, storage: Storage = localStorage) {
  storage.setItem(LANGUAGE_FROM_ACCOUNT_KEY, language)
}

/**
 * The account's language to switch to after sign-in, or null to keep the
 * current one.
 *
 * A language picked in this browser wins. i18next caches whatever it ends up
 * on, the fallback included, so a cached English, or the instance's default
 * language (APP_LANGUAGE), says nothing until
 * the account set a language here; any other cached language not taken from
 * the account was picked here before picks were marked, or came from a
 * `?lng=` link, and wins too. Once the account set one, a cached language
 * other than that one came later from the browser and wins the same way.
 */
export function accountLanguageToApply(
  accountLanguage: unknown,
  currentLanguage: string | undefined,
  storage: Storage = localStorage,
  defaultLanguage: SupportedLang = DEFAULT_LANGUAGE,
): SupportedLang | null {
  if (typeof accountLanguage !== 'string' || !accountLanguage) return null
  if (storage.getItem(LANGUAGE_CHOSEN_KEY)) return null
  const cached = storage.getItem(I18N_CACHE_KEY)
  const fromAccount = storage.getItem(LANGUAGE_FROM_ACCOUNT_KEY)
  if (cached) {
    const cachedLang = resolveSupportedLang(cached)
    const untouched = fromAccount ? [resolveSupportedLang(fromAccount)] : ['en', defaultLanguage]
    if (!untouched.includes(cachedLang)) return null
  }
  const target = resolveSupportedLang(accountLanguage)
  return target === resolveSupportedLang(currentLanguage) ? null : target
}
