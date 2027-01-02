// The supermarkets' side of "Compare prices" (ADR F0072): what ends today, what
// a search finds as it is typed, and what a photographed product costs there.
import { useState } from 'react'

import { LoadingNotice } from '@/components/loading-notice'
import { MarketProductRow } from '@/components/market-price-rows'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { useMarketOverview, useMarketSearch, useSimilarProducts } from '@/hooks/use-market-prices'
import { useMarketText } from '@/hooks/use-market-text'
import { judge, type MarketProduct } from '@/lib/supermarket-prices'
import { cn } from '@/lib/utils'

const SHOWN = 10
const CARD = 'divide-y overflow-hidden rounded-xl border bg-card'
const NOTE = 'rounded-xl border bg-card p-6 text-center text-sm text-muted-foreground'

/** With nothing typed, the offers that end today. */
export function MarketResults({ text, onOpen }: { text: string; onOpen: (product: MarketProduct) => void }) {
  const { t, date } = useMarketText()
  const overview = useMarketOverview()
  const search = useMarketSearch(text)
  const [more, setMore] = useState<string | null>(null)
  const products = (search.asked ? search.data?.products : overview.data?.ending_today) ?? []
  const shown = more === text ? products : products.slice(0, SHOWN)
  const { isError, refetch } = search.asked ? search : overview
  const waiting = search.asked ? !search.data && !search.isError : overview.isPending
  const markets = overview.data?.markets ?? []
  const read = markets.map((market) => market.last_collected_on ?? '').sort().at(-1)
  const unread = markets.reduce((sum, market) => sum + market.flyers_not_read_yet, 0)
  const title = search.asked
    ? (search.data ? t('marketPrices.found', { number: search.data.total }) : t('marketPrices.markets'))
    : t('marketPrices.endingToday')
  return (
    <section aria-labelledby="market-results" className="space-y-2">
      <div className="flex flex-wrap items-baseline justify-between gap-x-3">
        <h2 id="market-results" className="text-sm font-medium" aria-live="polite">{title}</h2>
        <p className="text-xs text-muted-foreground">
          {[read && t('marketPrices.readOn', { date: date(read) }), unread > 0 && t('marketPrices.stillReading', { number: unread })]
            .filter(Boolean).join('. ')}
        </p>
      </div>
      {waiting ? <LoadingNotice message={t('common.loading')}><Skeleton className="h-40 rounded-xl" /></LoadingNotice>
        : isError ? (
          <div role="alert" className="flex flex-wrap items-center gap-3 rounded-xl border bg-card p-4 text-sm">
            {t('common.error')}<Button variant="outline" size="sm" onClick={() => refetch()}>{t('common.retry')}</Button>
          </div>
        ) : products.length === 0 ? (
          <p className={NOTE}>{t(search.asked ? 'marketPrices.foundNone' : 'marketPrices.noneEnding')}</p>
        ) : (
          <>
            <ul className={cn(CARD, search.asked && search.isStale && 'opacity-60')}>
              {shown.map((product) => <MarketProductRow key={product.id} product={product} onOpen={() => onOpen(product)} />)}
            </ul>
            {products.length > shown.length && (
              <Button variant="outline" className="h-11 sm:h-9" onClick={() => setMore(text)}>
                {t('priceCheck.showMore', { number: products.length - shown.length })}
              </Button>
            )}
          </>
        )}
    </section>
  )
}

/** What the product of a check costs in the supermarkets, against the price on
 * the tag in front of the person. */
export function MarketMatches({ label, tag, at, onOpen }: {
  label: string
  tag: string | null
  /** The supermarket the person is in. */
  at: string | null
  onOpen: (product: MarketProduct) => void
}) {
  const { t, money, until } = useMarketText()
  const { data: products, isPending, isError, refetch } = useSimilarProducts(label)
  const verdict = products ? judge(products, tag ? Number(tag) : null, at) : null
  const best = verdict && verdict.kind !== 'none' ? verdict.best : null
  const good = verdict?.kind === 'cheaper' || verdict?.kind === 'here'
  return (
    <section aria-labelledby="market-matches" className="space-y-2">
      <h2 id="market-matches" className="text-sm font-medium">{t('marketPrices.markets')}</h2>
      {isPending ? <LoadingNotice message={t('common.loading')}><Skeleton className="h-40 rounded-xl" /></LoadingNotice>
        : isError ? (
          <div role="alert" className="flex flex-wrap items-center gap-3 rounded-xl border bg-card p-4 text-sm">
            {t('common.error')}<Button variant="outline" size="sm" onClick={() => refetch()}>{t('common.retry')}</Button>
          </div>
        ) : products.length === 0 ? <p className={NOTE}>{t('marketPrices.foundNone')}</p> : (
          <>
            <div className={cn('space-y-1 rounded-xl border p-4', good
              ? 'bg-emerald-50 dark:bg-emerald-400/10' : 'bg-card')}>
              <p className={cn('text-lg font-semibold tracking-tight', good && 'text-emerald-800 dark:text-emerald-300')}>
                {verdict?.kind === 'cheaper'
                  ? t('marketPrices.cheaperAt', { amount: money(verdict.saves), market: verdict.best.market_name })
                  : verdict?.kind === 'here' ? t('marketPrices.cheapestHere')
                    : best ? `${best.market_name}: ${money(best.price, best.currency)}` : t('marketPrices.noOfferToday')}
              </p>
              {best && (
                <p className="text-sm break-words text-muted-foreground">
                  {verdict?.kind === 'lowest'
                    ? `${t('marketPrices.lowestToday')} · ${until(best)}`
                    : `${best.market_name}: ${money(best.price, best.currency)} · ${until(best)}`}
                  {best.club && ` · ${t('marketPrices.club')}`} · {best.name}
                </p>
              )}
            </div>
            <ul className={CARD}>
              {products.filter((product) => product.exact).map((product) => (
                <MarketProductRow key={product.id} product={product} here={at} onOpen={() => onOpen(product)} />
              ))}
            </ul>
            {products.some((product) => !product.exact) && (
              <>
                <h3 className="pt-2 text-sm font-medium">{t('marketPrices.similar')}</h3>
                <ul className={CARD}>
                  {products.filter((product) => !product.exact).map((product) => (
                    <MarketProductRow key={product.id} product={product} here={at} onOpen={() => onOpen(product)} />
                  ))}
                </ul>
              </>
            )}
          </>
        )}
    </section>
  )
}
