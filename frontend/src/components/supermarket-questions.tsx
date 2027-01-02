// What the admin answers about supermarket prices (ADR F0072): whether two
// names are one product, and whether an offer was read right off a flyer.
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { ChevronDown, Sparkles } from 'lucide-react'
import { toast } from 'sonner'

import { FlyerLink, SupermarketOfferDialog } from '@/components/supermarket-offer-dialog'
import { Button } from '@/components/ui/button'
import { useDateLocale, useDisplayLocale } from '@/hooks/use-display-locale'
import { formatCurrency } from '@/lib/format'
import {
  SUPERMARKET_ADMIN_KEY, supermarketAdminApi, supermarketAdminError,
  type Answered, type OfferAnswer, type OfferQuestion, type PairQuestion, type SupermarketAdminState,
} from '@/lib/supermarket-admin'
import { cn } from '@/lib/utils'

const SHOWN = 10
const ANSWERS = {
  same: 'supermarketAdmin.same', different: 'supermarketAdmin.different',
  use: 'supermarketAdmin.used', leave_out: 'supermarketAdmin.leftOut',
} as const
const BUTTON = 'max-sm:min-h-11'

type Answer =
  | { kind: 'pair'; id: string; answer: 'same' | 'different' }
  | { kind: 'offer'; id: string; answer: OfferAnswer }

export function SupermarketQuestions({ state }: { state: SupermarketAdminState }) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [shown, setShown] = useState(SHOWN)
  const [correcting, setCorrecting] = useState<OfferQuestion | null>(null)
  const refresh = () => queryClient.invalidateQueries({ queryKey: SUPERMARKET_ADMIN_KEY })

  const answer = useMutation({
    mutationFn: (said: Answer) => said.kind === 'pair'
      ? supermarketAdminApi.answerPair(said.id, said.answer)
      : supermarketAdminApi.answerOffer(said.id, said.answer),
    onSuccess: (_, said) => {
      setCorrecting(null)
      // Gone at once; the list read again brings what the answer settled.
      queryClient.setQueryData<SupermarketAdminState>(SUPERMARKET_ADMIN_KEY, (old) => old && {
        ...old, pairs: old.pairs.filter((pair) => pair.id !== said.id), offers: old.offers.filter((offer) => offer.id !== said.id),
      })
    },
    onError: (error) => toast.error(supermarketAdminError(t, error)),
    onSettled: refresh,
  })
  const undo = useMutation({
    mutationFn: supermarketAdminApi.undo,
    onError: (error) => toast.error(supermarketAdminError(t, error)),
    onSettled: refresh,
  })

  const total = state.offers.length + state.pairs.length
  // Offers first: they stop mattering when the flyer ends.
  const offers = state.offers.slice(0, shown)
  const pairs = state.pairs.slice(0, Math.max(0, shown - offers.length))

  return (
    <section aria-labelledby="supermarket-questions" className="space-y-2">
      <h2 id="supermarket-questions" className="text-sm font-semibold">
        {total ? t('supermarketAdmin.toConfirmCount', { number: total }) : t('supermarketAdmin.toConfirm')}
      </h2>
      <div className="overflow-hidden rounded-xl border bg-card">
        {total === 0 && <p className="p-6 text-sm text-muted-foreground">{t('supermarketAdmin.nothing')}</p>}
        <ul className="divide-y">
          {offers.map((offer) => (
            <OfferRow
              key={offer.id} offer={offer} busy={answer.isPending} onCorrect={() => setCorrecting(offer)}
              onAnswer={(said) => answer.mutate({ kind: 'offer', id: offer.id, answer: said })}
            />
          ))}
          {pairs.map((pair) => (
            <PairRow
              key={pair.id} pair={pair} busy={answer.isPending}
              onAnswer={(said) => answer.mutate({ kind: 'pair', id: pair.id, answer: said })}
            />
          ))}
        </ul>
        {total > shown && (
          <div className="border-t p-3">
            <Button variant="ghost" size="sm" className={BUTTON} onClick={() => setShown(Infinity)}>
              {t('recurring.showAll')}
            </Button>
          </div>
        )}
      </div>
      {state.answered.length > 0 && (
        <AnsweredList answered={state.answered} busy={undo.isPending} onUndo={(entry) => undo.mutate(entry)} />
      )}
      {correcting && (
        <SupermarketOfferDialog
          key={correcting.id} offer={correcting} busy={answer.isPending} onClose={() => setCorrecting(null)}
          onSave={(said) => answer.mutate({ kind: 'offer', id: correcting.id, answer: said })}
        />
      )}
    </section>
  )
}

function Row({ question, children, actions }: { question: string; children: React.ReactNode; actions: React.ReactNode }) {
  return (
    <li className="flex flex-col gap-3 p-4 lg:flex-row lg:items-center lg:justify-between">
      <div className="min-w-0 space-y-1 text-sm">
        <p className="font-medium">{question}</p>
        {children}
      </div>
      <div className="flex shrink-0 flex-wrap gap-2">{actions}</div>
    </li>
  )
}

function PairRow({ pair, busy, onAnswer }: {
  pair: PairQuestion
  busy: boolean
  onAnswer: (answer: 'same' | 'different') => void
}) {
  const { t } = useTranslation()
  return (
    <Row
      question={t('supermarketAdmin.sameQuestion')}
      actions={(
        <>
          <Button size="sm" className={BUTTON} disabled={busy} onClick={() => onAnswer('same')}>{t('supermarketAdmin.same')}</Button>
          <Button size="sm" variant="outline" className={BUTTON} disabled={busy} onClick={() => onAnswer('different')}>{t('supermarketAdmin.different')}</Button>
        </>
      )}
    >
      {[pair.one, pair.other].map((side, index) => (
        <p key={index} className="break-words">
          {side.name} <span className="text-muted-foreground">· {side.supermarkets.join(', ')}</span>
        </p>
      ))}
      {pair.suggestion && (
        <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <Sparkles size={13} className="shrink-0" aria-hidden="true" />{t(`supermarketAdmin.suggest_${pair.suggestion}`)}
        </p>
      )}
    </Row>
  )
}

function OfferRow({ offer, busy, onAnswer, onCorrect }: {
  offer: OfferQuestion
  busy: boolean
  onAnswer: (answer: OfferAnswer) => void
  onCorrect: () => void
}) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const dateLocale = useDateLocale()
  const prices = offer.other_price ? [offer.price, offer.other_price] : [offer.price]
  return (
    <Row
      question={t('supermarketAdmin.offerQuestion')}
      actions={(
        <>
          {prices.map((price) => (
            <Button key={price} size="sm" className={BUTTON} disabled={busy} onClick={() => onAnswer({ use: true, price })}>
              {t('supermarketAdmin.usePrice', { price: formatCurrency(Number(price), offer.currency, locale) })}
            </Button>
          ))}
          <Button size="sm" variant="outline" className={BUTTON} disabled={busy} onClick={onCorrect}>{t('supermarketAdmin.correct')}</Button>
          <Button size="sm" variant="outline" className={BUTTON} disabled={busy} onClick={() => onAnswer({ use: false })}>{t('supermarketAdmin.leaveOut')}</Button>
        </>
      )}
    >
      <p className="break-words">
        {offer.name} <span className="text-muted-foreground">· {t(offer.unit === 'KG' ? 'supermarketAdmin.perKilo' : 'supermarketAdmin.perUnit')}</span>
      </p>
      <p className="text-xs text-muted-foreground">
        {offer.supermarket} · {t('supermarketAdmin.validUntil', { date: new Date(`${offer.valid_until}T00:00:00`).toLocaleDateString(dateLocale) })}
      </p>
      <FlyerLink url={offer.flyer_url} />
    </Row>
  )
}

function AnsweredList({ answered, busy, onUndo }: {
  answered: Answered[]
  busy: boolean
  onUndo: (entry: Answered) => void
}) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const [open, setOpen] = useState(false)
  return (
    <div className="overflow-hidden rounded-xl border bg-card">
      <button
        type="button" aria-expanded={open} onClick={() => setOpen(!open)}
        className="flex min-h-11 w-full items-center justify-between gap-2 px-4 py-2 text-start text-sm font-medium hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none focus-visible:ring-inset"
      >
        {t('supermarketAdmin.answered')}
        <ChevronDown size={16} className={cn('shrink-0 text-muted-foreground transition-transform', open && 'rotate-180')} aria-hidden="true" />
      </button>
      {open && (
        <ul className="divide-y border-t">
          {answered.map((entry) => (
            <li key={`${entry.kind}-${entry.id}`} className="flex items-center justify-between gap-3 px-4 py-3 text-sm">
              <div className="min-w-0 space-y-0.5">
                <p className="break-words">{entry.one}</p>
                {entry.other && <p className="break-words text-muted-foreground">{entry.other}</p>}
                <p className="text-xs text-muted-foreground">
                  {t(entry.by_rule ? 'supermarketAdmin.byRule' : ANSWERS[entry.answer])}
                  {entry.answer === 'use' && entry.price && ` · ${formatCurrency(Number(entry.price), entry.currency ?? 'BRL', locale)}`}
                </p>
              </div>
              <Button
                size="sm" variant="outline" className={BUTTON} disabled={busy}
                aria-label={`${t('receipts.undo')}: ${entry.one}`} onClick={() => onUndo(entry)}
              >
                {t('receipts.undo')}
              </Button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
