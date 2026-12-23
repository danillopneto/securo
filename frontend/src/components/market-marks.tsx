import type { ReactNode } from 'react'
import { ArrowDown, ArrowUp, Building2, ChartCandlestick, Cpu, Landmark, Lock, Percent, ShoppingCart, type LucideIcon } from 'lucide-react'

import { rateToneOf } from '@/lib/market-watch'
import { toneOf } from '@/lib/stock-market'
import { cn } from '@/lib/utils'

/** A change with its direction as an arrow. Green and red say gain and loss;
 * `isRate` turns them into blue and orange, for a move that is neither. */
export function ChangeBadge({ value, isRate = false, children }: {
  value: number | null
  isRate?: boolean
  children: ReactNode
}) {
  if (value == null) return <span className="text-muted-foreground">—</span>
  const up = value > 0
  const tint = isRate
    ? cn(rateToneOf(value), up ? 'bg-blue-500/10' : 'bg-orange-500/10')
    : cn(toneOf(value), up ? 'bg-emerald-500/10' : 'bg-rose-500/10')
  const Arrow = up ? ArrowUp : ArrowDown
  return (
    <span
      className={cn(
        'inline-flex items-center gap-0.5 rounded-md px-1.5 py-0.5 font-medium @max-md:px-1 @max-md:text-xs',
        value === 0 ? 'bg-muted text-foreground' : tint,
      )}
    >
      {/* The sign is in the text, so the arrow says nothing new to a reader. */}
      {value !== 0 && <Arrow size={12} strokeWidth={2.5} aria-hidden="true" className="shrink-0" />}
      {children}
    </span>
  )
}

const TONES = {
  emerald: 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-400',
  amber: 'bg-amber-500/15 text-amber-700 dark:text-amber-400',
  sky: 'bg-sky-500/15 text-sky-700 dark:text-sky-400',
  violet: 'bg-violet-500/15 text-violet-700 dark:text-violet-400',
  orange: 'bg-orange-500/15 text-orange-700 dark:text-orange-400',
}

interface MarkLook {
  tone: keyof typeof TONES
  /** An icon, or a currency's own sign. */
  sign: LucideIcon | string
}

const MARKET_LOOKS: Record<string, MarkLook> = {
  ibovespa: { tone: 'emerald', sign: ChartCandlestick },
  ifix: { tone: 'amber', sign: Building2 },
  sp500: { tone: 'sky', sign: Landmark },
  nasdaq: { tone: 'violet', sign: Cpu },
  usd: { tone: 'emerald', sign: '$' },
  eur: { tone: 'sky', sign: '€' },
  gbp: { tone: 'violet', sign: '£' },
  btc: { tone: 'orange', sign: '₿' },
}

/** Decorative: the name is beside it. Left out where the table is narrow, so
 * the figures stay on screen. */
function Mark({ look: { tone, sign: Sign } }: { look: MarkLook }) {
  return (
    <span
      aria-hidden="true"
      className={cn('hidden size-7 shrink-0 items-center justify-center rounded-lg text-sm font-bold @md:flex', TONES[tone])}
    >
      {typeof Sign === 'string' ? Sign : <Sign size={15} />}
    </span>
  )
}

export function MarketMark({ item }: { item: string }) {
  return <Mark look={MARKET_LOOKS[item] ?? { tone: 'sky', sign: ChartCandlestick }} />
}

/** What a bond pays, at a glance: the Selic, inflation or a fixed rate. */
export function BondMark({ indexer }: { indexer: string | null }) {
  const look: MarkLook = indexer === 'SELIC'
    ? { tone: 'sky', sign: Percent }
    : indexer === 'IPCA' ? { tone: 'amber', sign: ShoppingCart } : { tone: 'violet', sign: Lock }
  return <Mark look={look} />
}
