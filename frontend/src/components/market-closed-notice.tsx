import { CalendarOff } from 'lucide-react'
import { Trans } from 'react-i18next'

import { useDateLocale } from '@/hooks/use-display-locale'
import type { ExchangeDay } from '@/lib/stock-market'

const CLOSED = { b3: 'stockMarket.b3Closed', new_york: 'stockMarket.newYorkClosed' } as const
const OPEN = { b3: 'stockMarket.b3Open', new_york: 'stockMarket.newYorkOpen' } as const

/** Which exchange has no trading today and when it is back (ADR F0065).
 * Nothing on a day all of them trade. */
export function MarketClosedNotice({ exchanges }: { exchanges: ExchangeDay[] }) {
  const dateLocale = useDateLocale()
  const closed = exchanges.filter((day) => !day.is_open)
  if (closed.length === 0) return null

  const sentence = (i18nKey: string, back: string | null = null) => (
    <Trans
      key={i18nKey}
      i18nKey={i18nKey}
      values={{
        date: back ? new Date(`${back}T12:00:00`).toLocaleDateString(dateLocale, { weekday: 'long', day: '2-digit', month: '2-digit' }) : '—',
      }}
      components={{ b: <span className="font-medium text-foreground" /> }}
    />
  )
  // Both back on the same day read as one sentence.
  const together = closed.length === 2 && closed[0].next_session === closed[1].next_session
  const sentences = together
    ? [sentence('stockMarket.bothClosed', closed[0].next_session)]
    : [
      ...closed.map((day) => sentence(CLOSED[day.exchange], day.next_session)),
      ...exchanges.filter((day) => day.is_open).map((day) => sentence(OPEN[day.exchange])),
    ]
  return (
    <div role="status" className="mb-3 flex items-start gap-2 rounded-lg border border-border bg-muted/40 px-3 py-2 text-sm text-muted-foreground">
      <CalendarOff size={16} className="mt-0.5 shrink-0" aria-hidden="true" />
      <p>{sentences.map((text, i) => <span key={i}>{i > 0 && ' '}{text}</span>)}</p>
    </div>
  )
}
