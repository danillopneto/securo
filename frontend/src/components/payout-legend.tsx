// What each asset paid in the period, in the chart's colours. It is the chart's
// legend, and has its figures where there is no mouse to hover with.
import { useState } from 'react'
import { useTranslation } from 'react-i18next'

import { Button } from '@/components/ui/button'
import type { AssetReceived } from '@/lib/payouts'

const FIRST = 9

export function PayoutLegend({ assets, colorOf, money }: {
  /** Largest first. */
  assets: AssetReceived[]
  colorOf: (code: string) => string
  money: (value: number) => string
}) {
  const { t } = useTranslation()
  const [whole, setWhole] = useState(false)
  const largest = assets[0]?.value ?? 0
  if (assets.length === 0) return null
  return (
    <div className="mt-4">
      <ul aria-label={t('assets.colAsset')} className="grid gap-x-8 gap-y-3 sm:grid-cols-2 lg:grid-cols-3">
        {(whole ? assets : assets.slice(0, FIRST)).map(({ key, value }) => (
          <li key={key} className="min-w-0">
            <div className="flex items-baseline gap-2 text-sm">
              <span className="min-w-0 truncate whitespace-nowrap font-medium">{key}</span>
              <span className="ms-auto shrink-0 font-semibold tabular-nums">{money(value)}</span>
            </div>
            <div aria-hidden="true" className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-muted">
              <div
                className="h-full min-w-0.5 rounded-full"
                style={{ width: `${largest > 0 ? Math.max(0, value / largest) * 100 : 0}%`, backgroundColor: colorOf(key) }}
              />
            </div>
          </li>
        ))}
      </ul>
      {assets.length > FIRST && (
        <Button variant="ghost" size="sm" className="mt-2" aria-expanded={whole} onClick={() => setWhole(!whole)}>
          {whole ? t('common.showLess') : t('common.showMore', { count: assets.length - FIRST })}
        </Button>
      )}
    </div>
  )
}
