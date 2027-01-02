import { useTranslation } from 'react-i18next'

import { useDateLocale, useDisplayLocale } from '@/hooks/use-display-locale'
import { formatCurrency } from '@/lib/format'
import type { MarketPrice } from '@/lib/supermarket-prices'

/** How a supermarket's price and its days are written. */
export function useMarketText() {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const dateLocale = useDateLocale()
  const money = (amount: string | number, currency = 'BRL') => formatCurrency(Number(amount), currency, locale)
  const date = (iso: string, options: Intl.DateTimeFormatOptions = { day: '2-digit', month: '2-digit' }) =>
    new Date(`${iso}T12:00:00`).toLocaleDateString(dateLocale, options)
  const today = new Date().toLocaleDateString('en-CA')
  const until = (price: MarketPrice) => {
    // The year only where it would be missed.
    if (!price.current) {
      return t('marketPrices.lastSeen', { date: date(price.last_seen_on, { day: '2-digit', month: '2-digit', year: '2-digit' }) })
    }
    if (!price.valid_until) return t('marketPrices.onOffer')
    return price.valid_until <= today ? t('marketPrices.untilToday') : t('marketPrices.until', { date: date(price.valid_until) })
  }
  /** What goes under the price. By the kilo, the price itself says it. */
  const perMeasure = (price: MarketPrice) => {
    if (price.unit === 'KG') return '/kg'
    return price.per_measure && price.measure ? `${money(price.per_measure, price.currency)}/${price.measure}` : null
  }
  return { t, money, date, until, perMeasure, today }
}
