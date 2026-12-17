import type { TFunction } from 'i18next'

import type { Asset, FixedIncomeTerms } from '@/types'

/** A maturity this close or closer is called out on the holding's line. */
export const MATURITY_SOON_DAYS = 30

/** Asset types that can carry a maturity: fixed income is kept as `investment`. */
export function canHaveMaturity(type: string): boolean {
  return type === 'investment'
}

const CREDIT_SUBTYPES = new Set(['cri', 'cra', 'debentures'])

/** A CRI, CRA or debenture: someone other than the bank owes it (ADR F0016). */
export function isCreditBond(terms: FixedIncomeTerms | null | undefined): boolean {
  return !!terms?.subtype && CREDIT_SUBTYPES.has(terms.subtype)
}

/** Who owes a credit bond, or its code when no one says: what tells two apart. */
export function creditBondLabel(terms: FixedIncomeTerms | null | undefined): string | null {
  if (!isCreditBond(terms)) return null
  return terms?.debtor || terms?.code || null
}

function percentNumber(value: number, locale: string): string {
  return new Intl.NumberFormat(locale, { maximumFractionDigits: 2 }).format(value)
}

/**
 * The rate in the words a Brazilian statement uses (ADR F0015): "113% CDI",
 * "100% CDI + 1,5%", "IPCA + 7,9%", "Pré 14,52%". Null when it can't be said.
 */
export function formatFixedIncomeRate(
  terms: FixedIncomeTerms | null | undefined,
  t: TFunction,
  locale: string,
): string | null {
  if (!terms?.index) return null
  const spread = terms.spread != null ? percentNumber(terms.spread, locale) : null
  switch (terms.index) {
    case 'cdi':
    case 'selic': {
      if (terms.percent == null) return null
      const indexName = t(terms.index === 'cdi' ? 'assets.rateCdi' : 'assets.rateSelic')
      const base = t('assets.rateShareOf', { percent: percentNumber(terms.percent, locale), index: indexName })
      return spread != null ? t('assets.ratePlus', { base, spread }) : base
    }
    case 'ipca':
      return spread != null ? t('assets.ratePlus', { base: t('assets.rateIpca'), spread }) : null
    case 'pre':
      return spread != null ? t('assets.ratePre', { spread }) : null
    default:
      return null
  }
}

function dayNumber(isoDate: string): number {
  const [year, month, day] = isoDate.split('-').map(Number)
  return Date.UTC(year, month - 1, day) / 86_400_000
}

export type MaturityState = { days: number; soon: boolean; past: boolean }

/** Days from `today` to the holding's maturity, both yyyy-MM-dd; null without one. */
export function maturityState(asset: Pick<Asset, 'maturity_date'>, today: string): MaturityState | null {
  if (!asset.maturity_date) return null
  const days = Math.round(dayNumber(asset.maturity_date) - dayNumber(today))
  return { days, soon: days >= 0 && days <= MATURITY_SOON_DAYS, past: days < 0 }
}

/** "vence 04/03/2027", "vence em 12 dias", "vence hoje" or "venceu 10/01/2026". */
export function formatMaturity(
  asset: Pick<Asset, 'maturity_date'>,
  today: string,
  t: TFunction,
  dateLocale: string,
): string | null {
  const state = maturityState(asset, today)
  if (!state || !asset.maturity_date) return null
  const date = new Date(asset.maturity_date + 'T00:00:00').toLocaleDateString(dateLocale)
  if (state.past) return t('assets.maturedOn', { date })
  if (state.days === 0) return t('assets.maturesToday')
  if (state.soon) return t('assets.maturesInDays', { count: state.days, date })
  return t('assets.maturesOnDate', { date })
}
