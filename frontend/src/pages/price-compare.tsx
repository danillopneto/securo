// Comparing a product's price (ADR F0046): a photo or a name, the product
// confirmed, then the prices online beside what was paid before.
import { useEffect, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { useSearchParams } from 'react-router-dom'
import { ArrowLeft, Loader2 } from 'lucide-react'
import { toast } from 'sonner'

import { PageHeader } from '@/components/page-header'
import { PriceCheckConfirm } from '@/components/price-check-confirm'
import { PriceCheckKey } from '@/components/price-check-key'
import { PriceCheckResult } from '@/components/price-check-result'
import { PriceCheckStart } from '@/components/price-check-start'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { useWorkspace } from '@/contexts/workspace-context'
import { useDateLocale, useDisplayLocale } from '@/hooks/use-display-locale'
import { useDocumentAiStatus } from '@/hooks/use-document-extraction'
import { usePriceCheck, useRecentChecks, useSearchesLeft, useSearchKey } from '@/hooks/use-price-check'
import { formatCurrency } from '@/lib/format'
import {
  PRICE_CHECK_KEY, priceCheckApi, priceCheckError, priceCheckErrorMessage, type CompareRequest, type PriceCheck,
  type RecentCheck,
} from '@/lib/price-check'

function RecentChecks({ checks, onOpen }: { checks: RecentCheck[]; onOpen: (id: string) => void }) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const dateLocale = useDateLocale()
  return (
    <section aria-labelledby="price-checks-recent" className="space-y-2">
      <div className="flex flex-wrap items-baseline justify-between gap-x-3">
        <h2 id="price-checks-recent" className="text-sm font-medium">{t('priceCheck.recent')}</h2>
        <p className="text-xs text-muted-foreground">{t('priceCheck.recentHint')}</p>
      </div>
      <ul className="divide-y overflow-hidden rounded-xl border bg-card">
        {checks.map((check) => (
          <li key={check.id}>
            <button type="button" onClick={() => onOpen(check.id)}
              className="flex w-full justify-between gap-3 p-4 text-start transition-colors hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring/50 focus-visible:outline-none focus-visible:ring-inset">
              <span className="min-w-0">
                <span className="block text-sm font-medium break-words">{check.label}</span>
                <span className="block text-xs text-muted-foreground">
                  {new Date(check.updated_at).toLocaleString(dateLocale, { dateStyle: 'short', timeStyle: 'short' })}
                </span>
              </span>
              <span className="shrink-0 text-end tabular-nums">
                {check.cheapest && <span className="block text-sm font-semibold">{formatCurrency(Number(check.cheapest), 'BRL', locale)}</span>}
                <span className="block text-xs text-muted-foreground">
                  {t(check.cheapest ? 'priceCheck.lowestOnline' : 'priceCheck.notFoundOnline')}
                </span>
              </span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  )
}

export default function PriceComparePage() {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const { canWrite } = useWorkspace()
  const reader = useDocumentAiStatus()
  const [params, setParams] = useSearchParams()
  const checkId = params.get('check')
  const [typed, setTyped] = useState<string | null>(null)
  const [correcting, setCorrecting] = useState(false)
  const [changingKey, setChangingKey] = useState(false)
  // The browser's own copy: the server deletes its one once read.
  const [photo, setPhoto] = useState<{ url: string; checkId: string | null } | null>(null)
  useEffect(() => () => { if (photo) URL.revokeObjectURL(photo.url) }, [photo])

  const key = useSearchKey(reader.available && canWrite)
  const hasKey = !!key.data?.has_key && !key.data.invalid
  const usage = useSearchesLeft(hasKey)
  const recent = useRecentChecks(reader.available)
  const query = usePriceCheck(reader.available ? checkId : null)
  const check = query.data
  const photoUrl = photo && photo.checkId === checkId ? photo.url : null

  const show = (found: PriceCheck) => {
    queryClient.setQueryData([PRICE_CHECK_KEY, found.id], found)
    setTyped(null)
    setCorrecting(false)
    if (found.id !== checkId) setParams({ check: found.id })
  }
  const startOver = () => {
    setTyped(null)
    setCorrecting(false)
    setPhoto(null)
    setParams({})
  }
  const send = useMutation({
    mutationFn: priceCheckApi.sendPhoto,
    onSuccess: (found, file) => {
      setPhoto({ url: URL.createObjectURL(file), checkId: found.id })
      show(found)
    },
    onError: (error) => toast.error(priceCheckError(t, error)),
  })
  const compare = useMutation({
    mutationFn: ({ id, product }: { id: string | null; product: CompareRequest }) => priceCheckApi.compare(id, product),
    onSuccess: show,
    onError: (error) => toast.error(priceCheckError(t, error)),
  })
  const searchAgain = (fresh: boolean) => {
    if (!check?.product?.name) return
    compare.mutate({ id: check.id, product: { ...check.product, name: check.product.name, store_price: check.store_price, fresh } })
  }

  // One step back: from the key or a correction to what was open, from a check to the start.
  let back: (() => void) | null = null
  if (reader.enabled) {
    if (changingKey) back = hasKey ? () => setChangingKey(false) : null
    else if (correcting && check) back = () => setCorrecting(false)
    else if (typed !== null || checkId) back = startOver
  }

  let content: React.ReactNode
  if (reader.status && !reader.enabled) {
    content = (
      <p role="status" className="rounded-xl border bg-card p-4 text-sm text-muted-foreground">{t('documentAi.errors.not_configured')}</p>
    )
  } else if ((canWrite && key.isLoading) || (checkId && query.isLoading)) {
    content = <Skeleton className="h-48 rounded-xl" />
  } else if (canWrite && key.isError) {
    content = (
      <div role="alert" className="flex flex-wrap items-center gap-3 rounded-xl border bg-card p-4 text-sm">
        {t('common.error')}
        <Button variant="outline" size="sm" onClick={() => key.refetch()}>{t('common.retry')}</Button>
      </div>
    )
  } else if (canWrite && key.data && (!hasKey || changingKey)) {
    content = <PriceCheckKey status={key.data} onDone={hasKey ? () => setChangingKey(false) : undefined} />
  } else if (check?.status === 'reading') {
    content = (
      <div className="max-w-2xl space-y-4 rounded-xl border bg-card p-4">
        {photoUrl && <img src={photoUrl} alt={t('priceCheck.photoAlt')} className="h-56 w-full rounded-lg bg-muted object-contain" />}
        <p role="status" className="flex items-center gap-2 text-sm">
          <Loader2 size={16} className="animate-spin" aria-hidden="true" />{t('priceCheck.reading')}
        </p>
      </div>
    )
  } else if (canWrite && (typed !== null || (check?.product && (check.status === 'read' || correcting)))) {
    const product = typed !== null ? { name: typed, brand: null, line: null, size: null } : check!.product!
    content = (
      <PriceCheckConfirm
        key={typed ?? check?.id} product={product} storePrice={typed !== null ? null : check!.store_price} photoUrl={typed === null ? photoUrl : null}
        busy={compare.isPending}
        onCompare={(confirmed) => compare.mutate({ id: typed !== null ? null : check!.id, product: confirmed })}
        onAnotherPhoto={startOver}
      />
    )
  } else if (check?.product && check.status !== 'read') {
    content = (
      <PriceCheckResult
        key={check.id} check={check} photoUrl={photoUrl} canWrite={canWrite} onNew={startOver}
        onCorrect={() => setCorrecting(true)} onSearch={searchAgain} onChangeKey={() => setChangingKey(true)}
      />
    )
  } else {
    // A check that is gone, or a photo that could not be read, leads back here.
    const failure = checkId && (query.isError ? t('common.error') : check?.error_code && priceCheckErrorMessage(t, check.error_code))
    content = (
      <>
        {failure && <p role="alert" className="rounded-xl border bg-card p-4 text-sm">{failure}</p>}
        {canWrite && (
          <PriceCheckStart
            sending={send.isPending} searchesLeft={usage.data?.searches_left ?? null} onPhoto={send.mutate}
            onTyped={setTyped} onChangeKey={() => setChangingKey(true)}
          />
        )}
        {recent.data && recent.data.length > 0 && <RecentChecks checks={recent.data} onOpen={(id) => setParams({ check: id })} />}
        {!canWrite && recent.data?.length === 0 && (
          <p className="rounded-xl border bg-card p-6 text-center text-sm text-muted-foreground">{t('priceCheck.recentNone')}</p>
        )}
      </>
    )
  }

  return (
    <div className="space-y-6">
      {back && (
        <button
          type="button" onClick={back} disabled={compare.isPending}
          className="mb-3 inline-flex min-h-11 cursor-pointer items-center gap-1.5 rounded-sm pe-2 text-xs font-medium text-muted-foreground transition-colors hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none disabled:pointer-events-none disabled:opacity-50 sm:min-h-0"
        >
          <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />{t('common.back')}
        </button>
      )}
      <PageHeader section={t('nav.groupShopping')} title={t('priceCheck.title')} />
      {content}
    </div>
  )
}
