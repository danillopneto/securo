import { useTranslation } from 'react-i18next'

import { formatFixedIncomeRate } from '@/lib/fixed-income'
import type { Asset } from '@/types'

/**
 * A fixed-income holding's terms in its detail panel (ADR F0015): maturity,
 * rate, grace period, issuer and income tax, each only when known; on a CRI,
 * CRA or debenture its debtor, code and distributor (ADR F0016).
 */
export function FixedIncomeTermsSummary({
  asset,
  today,
  locale,
  dateLocale,
}: {
  asset: Asset
  today: string
  locale: string
  dateLocale: string
}) {
  const { t } = useTranslation()
  const terms = asset.fixed_income_terms
  const date = (iso: string) => new Date(iso + 'T00:00:00').toLocaleDateString(dateLocale)
  const rows: [string, string][] = []
  if (asset.maturity_date) {
    const matured = asset.maturity_date < today
    rows.push([t('assets.maturityDate'), matured ? t('assets.maturedOn', { date: date(asset.maturity_date) }) : date(asset.maturity_date)])
  }
  const rate = formatFixedIncomeRate(terms, t, locale)
  if (rate) rows.push([t('assets.termsRate'), rate])
  if (terms?.grace_period_date) rows.push([t('assets.termsGrace'), date(terms.grace_period_date)])
  if (terms?.debtor) rows.push([t('assets.termsDebtor'), terms.debtor])
  if (terms?.code) rows.push([t('assets.termsCode'), terms.code])
  if (terms?.issuer) rows.push([t('assets.termsIssuer'), terms.issuer])
  if (terms?.distributor) rows.push([t('assets.termsDistributor'), terms.distributor])
  if (terms?.tax_exempt != null) {
    rows.push([t('assets.termsTax'), t(terms.tax_exempt ? 'assets.taxExempt' : 'assets.taxable')])
  }
  if (rows.length === 0) return null

  return (
    <section aria-labelledby={`terms-${asset.id}`} className="px-4 py-3 border-t border-border bg-muted/20 space-y-2">
      <h3 id={`terms-${asset.id}`} className="text-xs font-semibold">{t('assets.fixedIncomeTerms')}</h3>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-xs">
        {rows.map(([label, value]) => (
          <div key={label} className="contents">
            <dt className="text-muted-foreground">{label}</dt>
            <dd className="min-w-0 break-words">{value}</dd>
          </div>
        ))}
      </dl>
    </section>
  )
}
