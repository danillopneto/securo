// One product in the supermarkets (ADR F0072): who has it today, for how much,
// its flyers, its history and what was paid for it before.
import { useTranslation } from 'react-i18next'
import { Check, ListPlus } from 'lucide-react'

import { LoadingNotice } from '@/components/loading-notice'
import { MarketHistory } from '@/components/market-history'
import { FlyerAnchor, MarketDot, PriceFigure } from '@/components/market-price-rows'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { useMarketProduct, useSetListed } from '@/hooks/use-market-prices'
import { useMarketText } from '@/hooks/use-market-text'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { leadingPrice, shownPrices, type Paid } from '@/lib/supermarket-prices'

export function MarketProductDetailView({ id, canWrite }: { id: string; canWrite: boolean }) {
  const { t, money, until } = useMarketText()
  const { data: product, isPending, isError, refetch } = useMarketProduct(id)
  const setListed = useSetListed()

  if (isPending) return <LoadingNotice message={t('common.loading')}><Skeleton className="h-64 rounded-xl" /></LoadingNotice>
  if (isError) {
    return (
      <div role="alert" className="flex flex-wrap items-center gap-3 rounded-xl border bg-card p-4 text-sm">
        {t('common.error')}<Button variant="outline" size="sm" onClick={() => refetch()}>{t('common.retry')}</Button>
      </div>
    )
  }

  const best = leadingPrice(product)
  // What was just clicked, before the server says so.
  const listed = setListed.isPending ? setListed.variables.listed : product.listed
  return (
    <div className="space-y-4">
      <section aria-labelledby="market-product" className="flex flex-wrap items-center justify-between gap-3 rounded-xl border bg-card p-4">
        <div className="min-w-0 space-y-1">
          <p className="text-sm break-words text-muted-foreground">{product.name}</p>
          <h2 id="market-product" className="text-lg font-semibold tracking-tight tabular-nums">
            {best.market_name}: {money(best.price, best.currency)}{best.unit === 'KG' && '/kg'}
          </h2>
          <p className="text-sm text-muted-foreground">
            {[best.current && t('marketPrices.lowestToday'), until(best), best.club && t('marketPrices.club')].filter(Boolean).join(' · ')}
          </p>
        </div>
        {canWrite && (
          <Button variant={listed ? 'secondary' : 'outline'} className="h-11 w-full sm:h-9 sm:w-auto" aria-pressed={listed}
            disabled={setListed.isPending} onClick={() => setListed.mutate({ id: product.id, listed: !listed })}>
            {listed ? <Check /> : <ListPlus />}{t(listed ? 'marketPrices.onList' : 'marketPrices.addToList')}
          </Button>
        )}
      </section>
      <section aria-labelledby="market-offers" className="space-y-2">
        <h2 id="market-offers" className="text-sm font-medium">{t('marketPrices.markets')}</h2>
        <ul className="divide-y overflow-hidden rounded-xl border bg-card">
          {shownPrices(product).map((price, index) => (
            <li key={index} className="flex items-center gap-3 p-4">
              <MarketDot market={price.market} />
              <div className="min-w-0 flex-1">
                <p className="text-sm font-medium">{price.market_name}</p>
                <p className="text-xs break-words text-muted-foreground">
                  {[until(price), price.club && t('marketPrices.club')].filter(Boolean).join(' · ')}
                </p>
                {/* Another shop may write it otherwise, so the person judges. */}
                {price.name !== product.name && <p className="text-xs break-words text-muted-foreground">{price.name}</p>}
                <FlyerAnchor price={price} />
              </div>
              <PriceFigure price={price} />
            </li>
          ))}
        </ul>
      </section>
      <MarketHistory product={product} />
      {product.paid.length > 0 && <PaidBefore paid={product.paid} />}
    </div>
  )
}

function PaidBefore({ paid }: { paid: Paid[] }) {
  const { t } = useTranslation()
  const { money, date } = useMarketText()
  const { mask } = usePrivacyMode()
  return (
    <section aria-labelledby="market-paid" className="space-y-2">
      <h2 id="market-paid" className="text-sm font-medium">{t('marketPrices.paid')}</h2>
      <ul className="divide-y overflow-hidden rounded-xl border bg-card">
        {[...paid].reverse().slice(0, 10).map((one, index) => (
          <li key={index} className="flex items-center justify-between gap-3 px-4 py-3 text-sm">
            <span className="min-w-0">
              <span className="block font-medium break-words">{one.shop}</span>
              <span className="block text-xs break-words text-muted-foreground">
                {date(one.date, { day: '2-digit', month: '2-digit', year: 'numeric' })} · {one.description}
              </span>
            </span>
            <span className="shrink-0 font-semibold tabular-nums">{mask(money(one.price, one.currency))}</span>
          </li>
        ))}
      </ul>
    </section>
  )
}
