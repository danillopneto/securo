// How a supermarket's price reads (ADR F0072): whose it is, until when it
// counts, and what a kilo of it costs. An offer that ended is never shown as
// today's.
import { useTranslation } from 'react-i18next'
import { ChevronRight, ExternalLink } from 'lucide-react'

import { Hint } from '@/components/ui/tooltip'
import { useMarketText } from '@/hooks/use-market-text'
import { leadingPrice, marketColor, type MarketPrice, type MarketProduct } from '@/lib/supermarket-prices'
import { cn } from '@/lib/utils'

export function MarketDot({ market, className }: { market: string; className?: string }) {
  return (
    <span aria-hidden="true" className={cn('size-2.5 shrink-0 rounded-full', className)} style={{ background: marketColor(market) }} />
  )
}

export function FlyerAnchor({ price }: { price: Pick<MarketPrice, 'flyer_url'> & { current?: boolean } }) {
  const { t } = useTranslation()
  if (!price.flyer_url) return null
  const link = (
    <a href={price.flyer_url} target="_blank" rel="noopener noreferrer"
      className="inline-flex min-h-11 items-center gap-1.5 rounded-sm text-xs font-medium text-accent-foreground underline-offset-2 hover:underline focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none sm:min-h-8">
      {t('supermarketAdmin.openFlyer')}<ExternalLink size={13} className="shrink-0" aria-hidden="true" />
    </a>
  )
  return price.current ? link : <Hint label={t('marketPrices.oldFlyer')}>{link}</Hint>
}

/** The price and, under it, the kilo's. */
export function PriceFigure({ price }: { price: MarketPrice }) {
  const { t, money, perMeasure } = useMarketText()
  const below = price.normal_price && price.current
    ? t('marketPrices.normally', { amount: money(price.normal_price, price.currency) }) : null
  return (
    <span className="flex shrink-0 flex-col items-end text-end tabular-nums">
      <span className={cn('font-semibold', price.current ? 'text-base' : 'text-sm text-muted-foreground')}>
        {money(price.price, price.currency)}
      </span>
      {[perMeasure(price), below].map((line) => line && <span key={line} className="text-xs text-muted-foreground">{line}</span>)}
    </span>
  )
}

/** A product in a list, by its best price today or else the last one seen. */
export function MarketProductRow({ product, here, onOpen }: { product: MarketProduct; here?: string | null; onOpen: () => void }) {
  const { t, until } = useMarketText()
  const price = leadingPrice(product)
  return (
    <li>
      <button type="button" onClick={onOpen}
        className="flex w-full cursor-pointer items-center gap-3 p-4 text-start transition-colors hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring/50 focus-visible:outline-none focus-visible:ring-inset">
        <span className="min-w-0 flex-1 space-y-1">
          <span className="block text-sm font-medium break-words">{product.name}</span>
          <span className="flex flex-wrap items-center gap-x-1.5 text-xs text-muted-foreground">
            <MarketDot market={price.market} />
            <span>
              {[
                `${price.market_name}${price.market === here ? ` (${t('marketPrices.youAreHere')})` : ''}`,
                until(price), price.club && t('marketPrices.club'),
              ].filter(Boolean).join(' · ')}
            </span>
          </span>
        </span>
        <PriceFigure price={price} />
        <ChevronRight size={16} className="shrink-0 text-muted-foreground rtl:rotate-180" aria-hidden="true" />
      </button>
    </li>
  )
}
