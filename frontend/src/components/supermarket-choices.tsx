// Which supermarkets are collected, and the AI that suggests equal products (ADR F0072).
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'

import { Label } from '@/components/ui/label'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Switch } from '@/components/ui/switch'
import { useDateLocale } from '@/hooks/use-display-locale'
import {
  failureText, SUPERMARKET_ADMIN_KEY, supermarketAdminApi, type MarketState, type SupermarketAdminState,
} from '@/lib/supermarket-admin'
import { cn } from '@/lib/utils'

const NONE = 'none'
const WARNING = 'text-amber-700 dark:text-amber-400'

export function SupermarketChoices({ state, readOnly }: { state: SupermarketAdminState; readOnly: boolean }) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const save = useMutation({
    mutationFn: supermarketAdminApi.save,
    onSuccess: (saved) => queryClient.setQueryData(SUPERMARKET_ADMIN_KEY, saved),
    onError: () => toast.error(t('common.error')),
  })
  const { suggester } = state
  const locked = readOnly || save.isPending

  return (
    <>
      <section aria-labelledby="supermarket-markets" className="space-y-2">
        <h2 id="supermarket-markets" className="text-sm font-semibold">{t('supermarketAdmin.markets')}</h2>
        <ul className="divide-y overflow-hidden rounded-xl border bg-card">
          {state.markets.map((market) => (
            <li key={market.key} className="flex items-center justify-between gap-4 p-4">
              <div className="min-w-0 space-y-0.5">
                <p className="text-sm font-medium">{market.name} <span className="font-normal text-muted-foreground">· {market.city}</span></p>
                <MarketStatus market={market} on={state.collect && market.on} />
              </div>
              <Switch
                checked={market.on} disabled={locked || !state.collect || !market.can_read}
                aria-label={t('supermarketAdmin.collectMarket', { market: market.name })}
                onCheckedChange={(on) => save.mutate({ markets: { [market.key]: on } })}
              />
            </li>
          ))}
        </ul>
      </section>

      <section aria-labelledby="supermarket-collection" className="space-y-2">
        <h2 id="supermarket-collection" className="text-sm font-semibold">{t('supermarketAdmin.collection')}</h2>
        <div className="divide-y overflow-hidden rounded-xl border bg-card">
          <div className="flex items-center justify-between gap-4 p-4">
            <div className="min-w-0 space-y-0.5">
              <p id="collect-daily" className="text-sm font-medium">{t('supermarketAdmin.collectDaily')}</p>
              <p className="text-xs text-muted-foreground">{t('supermarketAdmin.collectDailyHint')}</p>
            </div>
            <Switch
              checked={state.collect} disabled={locked} aria-labelledby="collect-daily"
              onCheckedChange={(collect) => save.mutate({ collect })}
            />
          </div>
          {suggester.available && (
            <div className="flex flex-col gap-3 p-4 sm:flex-row sm:items-center sm:justify-between">
              <div className="min-w-0 space-y-0.5">
                <Label htmlFor="suggester">{t('supermarketAdmin.ai')}</Label>
                <p className="text-xs text-muted-foreground">{t('supermarketAdmin.aiHint')}</p>
                {suggester.error_code && <p role="status" className={cn('text-xs', WARNING)}>{t('supermarketAdmin.aiError')}</p>}
                {suggester.choices.length === 0 && (
                  <p className="text-xs text-muted-foreground">
                    {t('supermarketAdmin.aiNoConnections')}{' '}
                    <Link to="/agents/connections" className="text-primary hover:underline">{t('documentAi.settings.manageConnections')}</Link>
                  </p>
                )}
              </div>
              <Select
                value={suggester.connection_id ?? NONE} disabled={locked}
                onValueChange={(value) => save.mutate({ connection_id: value === NONE ? null : value })}
              >
                <SelectTrigger id="suggester" className="w-full shrink-0 max-sm:h-11! sm:w-64"><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value={NONE}>{t('documentAi.settings.off')}</SelectItem>
                  {suggester.connection_id && suggester.others_name && (
                    <SelectItem value={suggester.connection_id}>{t('supermarketAdmin.aiOthers', { name: suggester.others_name })}</SelectItem>
                  )}
                  {suggester.choices.map((choice) => (
                    <SelectItem key={choice.id} value={choice.id}>{choice.name} ({choice.model})</SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          )}
        </div>
      </section>
    </>
  )
}

function MarketStatus({ market, on }: { market: MarketState; on: boolean }) {
  const { t } = useTranslation()
  const locale = useDateLocale()
  const when = market.finished_at
    ? new Date(market.finished_at).toLocaleString(locale, { dateStyle: 'short', timeStyle: 'short' })
    : ''
  let text: string
  let warn = false
  if (!on) text = t('documentAi.settings.off')
  else if (!market.can_read) [text, warn] = [t('supermarketAdmin.needsReader'), true]
  else if (market.status === null) text = t('supermarketAdmin.neverRead')
  else if (market.status === 'failed') [text, warn] = [t('supermarketAdmin.failed', { when, reason: failureText(t, market.error_code) }), true]
  // Read, but not since yesterday or before: the collection did not run.
  else [text, warn] = [t('supermarketAdmin.offersRead', { number: market.offers, when }), !market.today]
  const flyers = on && market.flyers_read !== null && market.status !== null ? [
    t('supermarketAdmin.flyersRead', { number: market.flyers_read }),
    ...(market.flyers_waiting ? [t('supermarketAdmin.flyersLeft', { number: market.flyers_waiting })] : []),
    ...(market.flyers_failed ? [t('supermarketAdmin.flyersFailed', { number: market.flyers_failed })] : []),
  ].join(' · ') : null
  return (
    <>
      <p className={cn('text-xs', warn ? WARNING : 'text-muted-foreground')}>{text}</p>
      {flyers && <p className="text-xs text-muted-foreground">{flyers}</p>}
    </>
  )
}
