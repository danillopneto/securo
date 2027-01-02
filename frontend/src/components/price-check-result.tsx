// What a price check found (ADR F0046): the conclusion, what was paid before,
// and the listings, in the order the server gives them.
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Camera, ChevronDown, ExternalLink, ImageOff, Loader2, Pencil, RotateCcw, TriangleAlert } from 'lucide-react'

import { PriceCheckPhoto } from '@/components/price-check-photo'
import { Button } from '@/components/ui/button'
import { useDateLocale, useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { formatCurrency } from '@/lib/format'
import { conclude, priceCheckErrorMessage, productLabel, type Listing, type PriceCheck } from '@/lib/price-check'
import { cn } from '@/lib/utils'

const SHOWN = 5
const CARD = 'rounded-xl border bg-card p-4'

function useMoney() {
  const locale = useDisplayLocale()
  return (value: string | number, currency = 'BRL') => formatCurrency(Number(value), currency, locale)
}

/** Google's picture of a listing; an icon when there is none or it fails. */
function Thumbnail({ address }: { address: string | null }) {
  const [failed, setFailed] = useState(false)
  return (
    <span className="flex size-14 shrink-0 items-center justify-center overflow-hidden rounded-lg border bg-white text-slate-500">
      {address && !failed
        ? <img src={address} alt="" loading="lazy" referrerPolicy="no-referrer" className="size-full object-contain" onError={() => setFailed(true)} />
        : <ImageOff size={18} aria-hidden="true" />}
    </span>
  )
}

function Row({ title, url, detail, price, below, badge, thumbnail }: {
  title: string
  url?: string | null
  detail: string
  price: string
  /** The lines under the price; the empty ones are left out. */
  below: (string | null)[]
  badge?: React.ReactNode
  /** Undefined for a row that has no picture. */
  thumbnail?: string | null
}) {
  return (
    <li className="relative flex gap-3 py-3 first:pt-0 last:pb-0">
      {thumbnail !== undefined && <Thumbnail address={thumbnail} />}
      <div className="min-w-0 flex-1 space-y-1">
        {url ? (
          <a href={url} target="_blank" rel="noopener noreferrer"
            // The whole row opens it, so a finger has more than one line to hit.
            className="inline-flex max-w-full items-center gap-1.5 text-sm font-medium break-words underline-offset-2 after:absolute after:inset-0 after:rounded-lg hover:underline focus-visible:outline-none focus-visible:after:ring-2 focus-visible:after:ring-ring/50">
            <span className="min-w-0">{title}</span>
            <ExternalLink size={13} className="shrink-0 text-muted-foreground" aria-hidden="true" />
          </a>
        ) : <p className="text-sm font-medium break-words">{title}</p>}
        <p className="text-xs break-words text-muted-foreground">{detail}</p>
        {badge}
      </div>
      <div className="shrink-0 text-end tabular-nums">
        <p className="text-sm font-semibold">{price}</p>
        {below.map((line, index) => line && <p key={index} className="text-xs text-muted-foreground">{line}</p>)}
      </div>
    </li>
  )
}

function Badge({ children, doubtful = false }: { children: React.ReactNode; doubtful?: boolean }) {
  return (
    <span className={cn('inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium', doubtful
      ? 'bg-amber-50 text-amber-800 dark:bg-amber-400/10 dark:text-amber-300'
      : 'bg-emerald-50 text-emerald-700 dark:bg-emerald-400/10 dark:text-emerald-400')}>
      {doubtful && <TriangleAlert size={12} aria-hidden="true" />}{children}
    </span>
  )
}

function Folded({ title, open = false, children }: { title: string; open?: boolean; children: React.ReactNode }) {
  return (
    <details open={open} className="group rounded-xl border bg-card px-4">
      <summary className="flex min-h-12 cursor-pointer list-none items-center justify-between gap-3 text-sm font-medium [&::-webkit-details-marker]:hidden">
        {title}<ChevronDown size={16} className="shrink-0 transition-transform group-open:rotate-180" aria-hidden="true" />
      </summary>
      <ul className="divide-y pb-4">{children}</ul>
    </details>
  )
}

export function PriceCheckResult({ check, photoUrl, markets, canWrite, onNew, onCorrect, onSearch, onChangeKey }: {
  check: PriceCheck
  /** Undefined while the photo is on its way: its place is held. */
  photoUrl: string | null | undefined
  /** What the supermarkets nearby ask for it. */
  markets?: React.ReactNode
  canWrite: boolean
  onNew: () => void
  onCorrect: () => void
  /** Ask again: `fresh` spends a search even when the answer is recent. */
  onSearch: (fresh: boolean) => void
  onChangeKey: () => void
}) {
  const { t } = useTranslation()
  const dateLocale = useDateLocale()
  const { mask } = usePrivacyMode()
  const money = useMoney()
  const [all, setAll] = useState(false)
  const comparing = check.status === 'comparing'
  const day = (iso: string) => new Date(`${iso.slice(0, 10)}T12:00:00`).toLocaleDateString(dateLocale)
  // The server's "un" is one item of those the product holds.
  const byUnit = (amount: string, unit: string) => (unit === 'un' ? `${amount} ${t('priceCheck.each')}` : `${amount}/${unit}`)
  const perUnit = (price: string | null, unit: string | null) => (price && unit ? byUnit(money(price), unit) : null)

  const past = check.past ?? []
  const beside = past.length + check.packs.length + check.others.length > 0
  const online = check.same.find((listing) => listing.cheapest)
  // The cheapest is shown even when other shops come before it.
  const shown = all ? check.same : check.same.filter((item, index) => index < SHOWN || item.cheapest)
  const hidden = check.same.length - shown.length
  const cheapestPack = Math.min(...check.packs.map((pack) => Number(pack.each ?? pack.price)))
  const last = past.at(0)
  const conclusion = conclude(check)
  const headline = 'amount' in conclusion
    ? t(`priceCheck.conclusion.${conclusion.kind}`, { amount: money(conclusion.amount) })
    : t(`priceCheck.conclusion.${conclusion.kind}`)
  const cells = [
    check.store_price && {
      key: 'inStore', price: money(check.store_price), unit: perUnit(check.store_unit_price, check.unit),
      from: t('priceCheck.priceTag'), best: conclusion.kind === 'storeCheaper',
    },
    online && {
      key: 'online', price: money(online.price), unit: perUnit(online.unit_price, online.unit), from: online.shop,
      best: conclusion.kind === 'onlineCheaper',
    },
    last && {
      key: 'lastTime', price: mask(money(last.price, last.currency)), unit: null, from: day(last.date), best: false,
    },
  ].filter((cell) => !!cell)

  const listing = (item: Listing, index: number) => (
    <Row key={index} title={item.shop} url={item.url} detail={item.title} price={money(item.price)} thumbnail={item.thumbnail}
      below={[perUnit(item.unit_price, item.unit)]}
      badge={item.cheapest ? <Badge>{t('priceCheck.cheapest')}</Badge>
        : item.suspicious ? <Badge doubtful>{t('priceCheck.suspicious')}</Badge> : null} />
  )

  return (
    <div className="space-y-4">
      <section aria-labelledby="price-check-conclusion" className={cn(CARD, 'space-y-4')}>
        <div className="flex items-center gap-3">
          {photoUrl === undefined && <span aria-hidden="true" className="size-22 shrink-0 rounded-lg bg-muted" />}
          {photoUrl && <PriceCheckPhoto url={photoUrl} className="size-22 shrink-0" imageClassName="object-cover" />}
          <div className="min-w-0 space-y-1" aria-live="polite">
            <p className="text-sm break-words text-muted-foreground">{productLabel(check.product)}</p>
            <h2 id="price-check-conclusion" className="flex items-center gap-2 text-lg font-semibold tracking-tight">
              {comparing && <Loader2 size={18} className="shrink-0 animate-spin" aria-hidden="true" />}
              {comparing ? t('priceCheck.searching') : headline}
            </h2>
          </div>
        </div>
        {cells.length > 0 && (
          <dl className="flex flex-wrap gap-2">
            {cells.map((cell) => (
              <div key={cell.key} className={cn('min-w-24 flex-1 rounded-lg border p-3 tabular-nums', cell.best && 'border-primary bg-accent')}>
                <dt className={cn('text-xs', !cell.best && 'text-muted-foreground')}>{t(`priceCheck.cells.${cell.key}`)}</dt>
                <dd className="mt-1 font-semibold whitespace-nowrap">{cell.price}</dd>
                {[cell.unit, cell.from].map((text, index) => text && (
                  <dd key={index} className={cn('text-xs break-words', !cell.best && 'text-muted-foreground')}>{text}</dd>
                ))}
              </div>
            ))}
          </dl>
        )}
        {canWrite && (
          <div className="flex flex-wrap gap-2">
            <Button variant="outline" className="h-11 flex-1 px-2.5 has-[>svg]:px-2.5 sm:h-9 sm:flex-none" onClick={onNew}>
              <Camera />{t('priceCheck.newCheck')}
            </Button>
            <Button variant="outline" className="h-11 flex-1 px-2.5 has-[>svg]:px-2.5 sm:h-9 sm:flex-none" disabled={comparing} onClick={onCorrect}>
              <Pencil />{t('priceCheck.correct')}
            </Button>
          </div>
        )}
      </section>

      {markets}

      {/* On a phone the past purchases come first; on a wide screen the listings take the left column. */}
      <div className={cn('grid items-start gap-4', beside && 'lg:grid-cols-2 lg:grid-rows-[auto_1fr]')}>
        {past.length > 0 && (
          <section aria-labelledby="price-check-past" className={cn(CARD, 'space-y-3 lg:col-start-2')}>
            <div className="flex flex-wrap items-baseline justify-between gap-x-3">
              <h2 id="price-check-past" className="text-sm font-medium">{t('priceCheck.past.title')}</h2>
              <p className="text-xs text-muted-foreground">{t('priceCheck.past.hint')}</p>
            </div>
            <ul className="divide-y">
              {past.map((purchase, index) => (
                <Row key={index} title={purchase.shop} detail={`${day(purchase.date)} · ${purchase.description}`}
                  price={mask(money(purchase.price, purchase.currency))}
                  below={[purchase.unit_price && purchase.unit
                    ? byUnit(mask(money(purchase.unit_price, purchase.currency)), purchase.unit) : null]}
                  badge={purchase.lowest ? <Badge>{t('priceCheck.past.lowest')}</Badge> : null} />
              ))}
            </ul>
          </section>
        )}
        <section aria-labelledby="price-check-online" aria-busy={comparing}
          className={cn(CARD, 'space-y-3 lg:col-start-1 lg:row-span-2 lg:row-start-1')}>
          <div className="flex flex-wrap items-baseline justify-between gap-x-3">
            <h2 id="price-check-online" className="text-sm font-medium">{t('priceCheck.onlineTitle')}</h2>
            {check.searched_at && (
              <p className="text-xs text-muted-foreground">
                {t('priceCheck.readAt', { when: new Date(check.searched_at).toLocaleString(dateLocale, { dateStyle: 'short', timeStyle: 'short' }) })}
              </p>
            )}
          </div>
          {check.error_code && (
            <div role="alert" className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
              <p>{priceCheckErrorMessage(t, check.error_code)}</p>
              {canWrite && ['key_missing', 'key_rejected', 'quota_exhausted'].includes(check.error_code) && (
                <Button variant="link" className="h-11 px-0 text-accent-foreground sm:h-8" onClick={onChangeKey}>{t('priceCheck.changeKey')}</Button>
              )}
            </div>
          )}
          {check.same.length > 0 ? (
            <ul className="divide-y">{shown.map(listing)}</ul>
          ) : comparing ? (
            <p className="text-sm text-muted-foreground">{t('priceCheck.searching')}</p>
          ) : check.searched_at && !check.error_code && (
            <p className="text-sm text-muted-foreground">{t('priceCheck.noneSame')}</p>
          )}
          {(canWrite || hidden > 0) && (
            <div className="flex flex-wrap gap-2">
              {hidden > 0 && (
                <Button variant="outline" className="h-11 sm:h-9" onClick={() => setAll(true)}>
                  {t('priceCheck.showMore', { number: hidden })}
                </Button>
              )}
              {canWrite && !comparing && (
                // After a failure of the model, the search it already has is judged again.
                <Button variant="outline" className="h-11 sm:h-9" onClick={() => onSearch(check.status === 'done')}>
                  <RotateCcw />{t(check.status === 'done' ? 'priceCheck.searchAgain' : 'common.retry')}
                </Button>
              )}
            </div>
          )}
        </section>
        {(check.packs.length > 0 || check.others.length > 0) && (
          <div className="space-y-4 lg:col-start-2">
            {check.packs.length > 0 && (
              <Folded open title={t('priceCheck.packs', { number: check.packs.length, amount: money(cheapestPack) })}>
                {check.packs.map((pack, index) => (
                  <Row key={index} title={pack.shop} url={pack.url} thumbnail={pack.thumbnail} price={money(pack.each ?? pack.price)}
                    detail={t('priceCheck.packDetail', { number: pack.units, amount: money(pack.price) })} below={[t('priceCheck.each'), perUnit(pack.unit_price, pack.unit)]} />
                ))}
              </Folded>
            )}
            {check.others.length > 0 && (
              <Folded title={t('priceCheck.others', { number: check.others.length })}>
                {check.others.map((item, index) => (
                  <Row key={index} title={item.shop} url={item.url} thumbnail={item.thumbnail} detail={item.title} price={money(item.price)}
                    below={[perUnit(item.unit_price, item.unit), t(item.verdict === 'variant' ? 'priceCheck.otherVersion' : 'priceCheck.uncertain')]} />
                ))}
              </Folded>
            )}
          </div>
        )}
      </div>
    </div>
  )
}
