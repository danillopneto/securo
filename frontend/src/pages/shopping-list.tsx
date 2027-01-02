// What the workspace wants to buy, and where each thing is cheapest today (ADR F0072).
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { ArrowLeft, Plus, X } from 'lucide-react'

import { LoadingNotice } from '@/components/loading-notice'
import { MarketDot } from '@/components/market-price-rows'
import { PageHeader } from '@/components/page-header'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Skeleton } from '@/components/ui/skeleton'
import { Hint } from '@/components/ui/tooltip'
import { useWorkspace } from '@/contexts/workspace-context'
import { useListSuggestions, useMarketSearch, useSetListed, useShoppingList } from '@/hooks/use-market-prices'
import { useMarketText } from '@/hooks/use-market-text'
import { leadingPrice, MARKET_COLORS, planList, type MarketPrice, type MarketProduct } from '@/lib/supermarket-prices'
import { cn } from '@/lib/utils'

const FOUND = 8

export default function ShoppingListPage() {
  const { t, money } = useMarketText()
  const { canWrite } = useWorkspace()
  const [text, setText] = useState('')
  const [mode, setMode] = useState<'cheapest' | 'single'>('cheapest')
  const list = useShoppingList()
  const search = useMarketSearch(text, canWrite)
  const suggested = useListSuggestions(canWrite)
  const setListed = useSetListed()

  const products = list.data ?? []
  const listed = new Set(products.map((product) => product.id))
  const offered = ((search.asked ? search.data?.products : suggested.data) ?? []).filter((product) => !listed.has(product.id)).slice(0, FOUND)
  const plan = planList(products, mode)
  const total = mode === 'cheapest' ? plan.groups.reduce((sum, group) => sum + Math.round(group.total * 100), 0) / 100 : plan.groups[0]?.total
  const remove = canWrite ? (product: MarketProduct) => setListed.mutate({ id: product.id, listed: false }) : undefined

  return (
    <div className={cn('space-y-6', MARKET_COLORS)}>
      <Link to="/price-compare"
        className="mb-3 inline-flex min-h-11 items-center gap-1.5 rounded-sm pe-2 text-xs font-medium text-muted-foreground transition-colors hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none sm:min-h-0">
        <ArrowLeft className="h-3.5 w-3.5 rtl:rotate-180" aria-hidden="true" />{t('priceCheck.title')}
      </Link>
      <PageHeader section={t('nav.groupShopping')} title={t('marketPrices.list')} />

      {canWrite && (
        <section aria-label={t('marketPrices.listAdd')} className="space-y-3 rounded-xl border bg-card p-4">
          <div className="space-y-2">
            <Label htmlFor="shopping-list-add">{t('marketPrices.listAdd')}</Label>
            <Input id="shopping-list-add" type="search" className="h-11 sm:h-9" maxLength={120} autoComplete="off" value={text}
              placeholder={t('priceCheck.typePlaceholder')} onChange={(event) => setText(event.target.value)} />
          </div>
          {search.asked && search.data && !search.isStale && offered.length === 0 && (
            <p role="status" className="text-sm text-muted-foreground">{t('marketPrices.foundNone')}</p>
          )}
          {offered.length > 0 && (
            <div className="space-y-2">
              {!search.asked && <p className="text-xs text-muted-foreground">{t('marketPrices.listSuggestions')}</p>}
              <ul className="divide-y rounded-lg border">
                {offered.map((product) => {
                  const price = leadingPrice(product)
                  return (
                    <li key={product.id}>
                      <button type="button" disabled={setListed.isPending} onClick={() => setListed.mutate({ id: product.id, listed: true })}
                        className="flex min-h-11 w-full cursor-pointer items-center gap-3 px-3 py-2 text-start text-sm transition-colors hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring/50 focus-visible:outline-none focus-visible:ring-inset disabled:pointer-events-none disabled:opacity-50">
                        <Plus size={16} className="shrink-0 text-muted-foreground" aria-hidden="true" />
                        <span className="min-w-0 flex-1 break-words">{product.name}</span>
                        <span className={cn('shrink-0 tabular-nums', !price.current && 'text-muted-foreground')}>{money(price.price, price.currency)}</span>
                      </button>
                    </li>
                  )
                })}
              </ul>
            </div>
          )}
        </section>
      )}

      {list.isPending ? <LoadingNotice message={t('common.loading')}><Skeleton className="h-48 rounded-xl" /></LoadingNotice>
        : list.isError ? (
          <div role="alert" className="flex flex-wrap items-center gap-3 rounded-xl border bg-card p-4 text-sm">
            {t('common.error')}<Button variant="outline" size="sm" onClick={() => list.refetch()}>{t('common.retry')}</Button>
          </div>
        ) : products.length === 0 ? (
          <p className="rounded-xl border bg-card p-6 text-center text-sm text-muted-foreground">{t('marketPrices.listEmpty')}</p>
        ) : (
          <>
            {plan.groups.length > 0 && (
              <section className="flex flex-wrap items-end justify-between gap-x-10 gap-y-3">
                <div>
                  <p className="text-xs text-muted-foreground">
                    {mode === 'cheapest'
                      ? t('marketPrices.listTotal', { number: products.length - plan.none.length })
                      : plan.groups[0].name}
                  </p>
                  <p className="text-3xl font-semibold tracking-tight tabular-nums" aria-live="polite">{money(total)}</p>
                </div>
                <div role="group" aria-label={t('marketPrices.list')} className="flex flex-wrap gap-2">
                  {(['cheapest', 'single'] as const).map((one) => (
                    <button key={one} type="button" aria-pressed={mode === one} onClick={() => setMode(one)}
                      className={cn('min-h-11 cursor-pointer rounded-md border px-3 text-sm font-medium transition-colors focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none sm:min-h-9',
                        mode === one ? 'border-primary bg-accent text-accent-foreground' : 'bg-card hover:bg-muted')}>
                      {t(one === 'cheapest' ? 'marketPrices.listCheapest' : 'marketPrices.listSingle')}
                    </button>
                  ))}
                </div>
              </section>
            )}
            {plan.groups.map((group) => (
              <section key={group.market} aria-labelledby={`list-${group.market}`} className="space-y-2">
                <div className="flex flex-wrap items-baseline justify-between gap-3">
                  <h2 id={`list-${group.market}`} className="flex items-center gap-2 text-sm font-semibold"><MarketDot market={group.market} />{group.name}</h2>
                  <p className="text-sm font-semibold tabular-nums">
                    {money(group.total)}
                    {mode === 'single' && <span className="ms-2 font-normal text-muted-foreground">{group.items.length}/{products.length}</span>}
                  </p>
                </div>
                <Items items={group.items} onRemove={remove} />
                {group.missing.length > 0 && (
                  <p className="text-xs text-muted-foreground">
                    {t('marketPrices.noOfferToday')}: {group.missing.map((product) => product.name).join('; ')}
                  </p>
                )}
              </section>
            ))}
            {plan.none.length > 0 && (
              <section aria-labelledby="list-none" className="space-y-2">
                <h2 id="list-none" className="text-sm font-semibold">{t('marketPrices.noOfferToday')}</h2>
                <Items items={plan.none.map((product) => ({ product, price: leadingPrice(product) }))} onRemove={remove} />
              </section>
            )}
          </>
        )}
    </div>
  )
}

function Items({ items, onRemove }: {
  items: { product: MarketProduct; price: MarketPrice }[]
  onRemove?: (product: MarketProduct) => void
}) {
  const { t, money, until } = useMarketText()
  const navigate = useNavigate()
  return (
    <ul className="divide-y overflow-hidden rounded-xl border bg-card">
      {items.map(({ product, price }) => (
        <li key={product.id} className="flex items-stretch">
          <button type="button" onClick={() => navigate(`/price-compare?product=${product.id}&from=list`)}
            className="flex min-w-0 flex-1 cursor-pointer items-center gap-3 px-4 py-3 text-start transition-colors hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring/50 focus-visible:outline-none focus-visible:ring-inset">
            <span className="min-w-0 flex-1">
              <span className="block text-sm font-medium break-words">{product.name}</span>
              <span className="block text-xs text-muted-foreground">
                {[!price.current && price.market_name, until(price), price.club && t('marketPrices.club')].filter(Boolean).join(' · ')}
              </span>
            </span>
            <span className={cn('shrink-0 text-sm font-semibold tabular-nums', !price.current && 'text-muted-foreground')}>
              {money(price.price, price.currency)}{price.unit === 'KG' && '/kg'}
            </span>
          </button>
          {onRemove && (
            <Hint label={t('common.delete')}>
              <Button variant="ghost" size="icon" aria-label={t('marketPrices.listRemove', { name: product.name })} onClick={() => onRemove(product)}
                className="me-1 size-11 shrink-0 self-center text-muted-foreground hover:text-destructive sm:size-9">
                <X aria-hidden="true" />
              </Button>
            </Hint>
          )}
        </li>
      ))}
    </ul>
  )
}
