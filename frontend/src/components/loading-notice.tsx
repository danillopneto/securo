import { Loader2 } from 'lucide-react'

import { cn } from '@/lib/utils'

/** Says what is being fetched when the wait can take seconds, above the shape
 * of what is coming (`children`) or alone in the room it will take. */
export function LoadingNotice({ message, className, style, children }: {
  message: string
  className?: string
  style?: React.CSSProperties
  children?: React.ReactNode
}) {
  return (
    <div role="status" data-loading-notice="" className={cn('space-y-2', className)} style={style}>
      <p className="flex items-center gap-2 text-sm text-muted-foreground">
        <Loader2 size={16} className="shrink-0 animate-spin" aria-hidden="true" />
        {message}
      </p>
      {children}
    </div>
  )
}
