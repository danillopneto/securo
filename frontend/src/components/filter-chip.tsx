import type { ReactNode } from 'react'
import { X } from 'lucide-react'

interface FilterChipProps {
  icon: ReactNode
  label: string
  value: string
  tint?: string
  onRemove: () => void
}

/** One applied filter; a click takes it off. */
export function FilterChip({ icon, label, value, tint, onRemove }: FilterChipProps) {
  return (
    <button
      type="button"
      onClick={onRemove}
      className="group inline-flex h-7 shrink-0 items-center gap-1.5 rounded-full border border-border/80 bg-muted/50 ps-2 pe-1.5 text-[11.5px] text-foreground transition-colors hover:border-destructive/40 hover:bg-destructive/5"
      style={tint ? { borderColor: `${tint}55`, backgroundColor: `${tint}12` } : undefined}
    >
      <span
        className="flex items-center text-muted-foreground group-hover:text-destructive"
        style={tint ? { color: tint } : undefined}
      >
        {icon}
      </span>
      <span className="text-muted-foreground">{label}:</span>
      <span className="max-w-[140px] truncate font-medium text-foreground">
        {value}
      </span>
      <span className="ms-0.5 inline-flex h-4 w-4 items-center justify-center rounded-full text-muted-foreground/70 group-hover:text-destructive">
        <X size={11} />
      </span>
    </button>
  )
}
