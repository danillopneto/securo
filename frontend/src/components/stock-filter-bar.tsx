import { useState, type ReactNode } from 'react'
import { ChevronLeft, ChevronRight, Coins, Layers, Landmark, ListFilter, Search, Tag, X } from 'lucide-react'
import { useTranslation } from 'react-i18next'

import {
  DropdownMenu, DropdownMenuCheckboxItem, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel,
  DropdownMenuPortal, DropdownMenuSeparator, DropdownMenuSub, DropdownMenuSubContent,
  DropdownMenuSubTrigger, DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { useDisplayLocale } from '@/hooks/use-display-locale'
import { useMediaQuery } from '@/hooks/use-media-query'
import {
  isStockFiltering, NO_STOCK_FILTER, stockFilterOptions,
  type StockFilter, type StockFilterKey, type HoldingLike,
} from '@/lib/stock-market'
import { cn } from '@/lib/utils'

const LABEL = 'px-2 py-1 text-[10.5px] font-semibold uppercase tracking-[0.08em] text-muted-foreground'

/** On the pointer's way to the options, Radix hands focus to the first menu
 * itself, and would close them at the first choice. Only another row closes them. */
function keepOpenOnMenuFocus(event: Event) {
  if (event.target instanceof Element && event.target.getAttribute('role') === 'menu') event.preventDefault()
}

/** Search, filters and what is applied, with the look of the transactions filter bar. */
export function StockFilterBar({ positions, shownCount, filter, onChange, typeName, nameOfClass }: {
  positions: HoldingLike[]
  shownCount: number
  filter: StockFilter
  onChange: (filter: StockFilter) => void
  typeName: (type: string) => string
  nameOfClass?: (assetClass: string) => string
}) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const filtering = isStockFiltering(filter)
  // A phone has no room for a menu beside the menu: the options take its place.
  const narrow = useMediaQuery('(max-width: 639px)')
  const [openKey, setOpenKey] = useState<StockFilterKey | null>(null)

  const sections = ([
    { key: 'class', label: t('investments.colClass'), Icon: Layers, nameOf: nameOfClass ?? ((value: string) => value) },
    { key: 'type', label: t('assets.type'), Icon: Tag, nameOf: typeName },
    { key: 'wallet', label: t('stockMarket.colWallet'), Icon: Landmark, nameOf: (value: string) => value },
    { key: 'currency', label: t('assets.currency'), Icon: Coins, nameOf: (value: string) => value },
  ] satisfies { key: StockFilterKey; [field: string]: unknown }[]).map((section) => ({
    ...section,
    options: stockFilterOptions(positions, section.key)
      .map((value) => ({ value, name: section.nameOf(value) }))
      .sort((a, b) => a.name.localeCompare(b.name, locale)),
  }))
  // With one value there is nothing to choose.
  const choices = sections.filter(({ options }) => options.length > 1)

  const toggle = (key: StockFilterKey, value: string) => {
    const chosen = filter[key]
    onChange({
      ...filter,
      [key]: chosen.includes(value) ? chosen.filter((other) => other !== value) : [...chosen, value],
    })
  }

  const summaryOf = ({ key, nameOf }: (typeof sections)[number]) => {
    const chosen = filter[key]
    if (chosen.length > 1) return t('transactions.filtersBar.nSelected', { count: chosen.length })
    return chosen.length === 1 ? nameOf(chosen[0]) : null
  }

  const rowOf = (section: (typeof sections)[number]) => {
    const summary = summaryOf(section)
    return (
      <>
        <section.Icon size={14} aria-hidden="true" className="text-muted-foreground" />
        <span className="flex-1">{section.label}</span>
        {summary && <span className="max-w-[90px] truncate text-[11px] text-muted-foreground">{summary}</span>}
      </>
    )
  }

  const optionsOf = ({ key, options }: (typeof sections)[number]) => (
    <>
      {options.map(({ value, name }) => (
        <DropdownMenuCheckboxItem
          key={value}
          textValue={name}
          checked={filter[key].includes(value)}
          // Stays open: several values are often picked in a row.
          onSelect={(event) => { event.preventDefault(); toggle(key, value) }}
          className="py-2 text-[13px] sm:py-1.5"
        >
          <span className="min-w-0 flex-1 truncate text-start">{name}</span>
        </DropdownMenuCheckboxItem>
      ))}
      {filter[key].length > 0 && (
        <>
          <DropdownMenuSeparator />
          <DropdownMenuItem
            onSelect={(event) => { event.preventDefault(); onChange({ ...filter, [key]: [] }) }}
            className="text-[12px] text-muted-foreground"
          >
            <X size={12} aria-hidden="true" />
            {t('transactions.filtersBar.clearSelection')}
          </DropdownMenuItem>
        </>
      )}
    </>
  )

  const opened = narrow ? choices.find(({ key }) => key === openKey) : undefined

  return (
    <div
      role="group"
      aria-label={t('stockMarket.filters')}
      className="mb-3 rounded-xl border border-border bg-card shadow-sm transition-colors focus-within:border-primary/40 focus-within:ring-[3px] focus-within:ring-primary/10"
    >
      <div className="flex items-center gap-1.5 px-2 py-1.5">
        <label className="flex min-h-9 min-w-0 flex-1 cursor-text items-center gap-2 px-2.5">
          <Search size={15} aria-hidden="true" className="shrink-0 text-muted-foreground" />
          <input
            type="text"
            value={filter.search}
            onChange={(event) => onChange({ ...filter, search: event.target.value })}
            placeholder={t('stockMarket.searchPlaceholder')}
            aria-label={t('stockMarket.searchPlaceholder')}
            className="min-w-0 flex-1 border-0 bg-transparent text-[13.5px] outline-none placeholder:text-muted-foreground"
          />
        </label>
        {choices.length > 0 && (
          <DropdownMenu onOpenChange={() => setOpenKey(null)}>
            <DropdownMenuTrigger asChild>
              <button
                type="button"
                className={cn(
                  'inline-flex h-8 shrink-0 cursor-pointer items-center gap-1.5 rounded-md border border-muted-foreground bg-card px-2.5 text-[12px] font-medium text-muted-foreground transition-colors',
                  'hover:bg-muted hover:text-foreground data-[state=open]:bg-muted data-[state=open]:text-foreground',
                  'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                  filtering && 'border-primary text-primary hover:text-primary data-[state=open]:text-primary',
                )}
              >
                <ListFilter size={13} aria-hidden="true" />
                {t('stockMarket.filters')}
              </button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" sideOffset={6} className="w-[min(18rem,calc(100vw-2rem))] sm:w-[240px]">
              {opened ? (
                <>
                  <DropdownMenuItem
                    onSelect={(event) => { event.preventDefault(); setOpenKey(null) }}
                    className="gap-1 text-xs font-medium text-muted-foreground"
                  >
                    <ChevronLeft size={14} aria-hidden="true" className="rtl:rotate-180" />
                    {t('common.back')}
                  </DropdownMenuItem>
                  <DropdownMenuLabel className={LABEL}>{opened.label}</DropdownMenuLabel>
                  {optionsOf(opened)}
                </>
              ) : (
                <>
                  <DropdownMenuLabel className={LABEL}>{t('transactions.filtersBar.filterBy')}</DropdownMenuLabel>
                  {choices.map((section) => (narrow ? (
                    <DropdownMenuItem
                      key={section.key}
                      textValue={section.label}
                      onSelect={(event) => { event.preventDefault(); setOpenKey(section.key) }}
                      className="py-2 text-[13px]"
                    >
                      {rowOf(section)}
                      <ChevronRight size={14} aria-hidden="true" className="text-muted-foreground rtl:rotate-180" />
                    </DropdownMenuItem>
                  ) : (
                    <DropdownMenuSub key={section.key}>
                      <DropdownMenuSubTrigger textValue={section.label} className="text-[13px]">{rowOf(section)}</DropdownMenuSubTrigger>
                      <DropdownMenuPortal>
                        <DropdownMenuSubContent
                          sideOffset={6}
                          className="max-h-[320px] w-[220px] overflow-y-auto rounded-xl"
                          onFocusOutside={keepOpenOnMenuFocus}
                        >
                          {optionsOf(section)}
                        </DropdownMenuSubContent>
                      </DropdownMenuPortal>
                    </DropdownMenuSub>
                  )))}
                  {filtering && (
                    <>
                      <DropdownMenuSeparator />
                      <DropdownMenuItem onSelect={() => onChange(NO_STOCK_FILTER)} className="text-[12.5px] text-muted-foreground">
                        <X size={13} aria-hidden="true" />
                        {t('transactions.clearFilters')}
                      </DropdownMenuItem>
                    </>
                  )}
                </>
              )}
            </DropdownMenuContent>
          </DropdownMenu>
        )}
      </div>
      {filtering && (
        <div className="flex flex-wrap items-center gap-1 border-t border-border/60 px-2 py-1.5">
          {sections.flatMap(({ key, label, Icon, nameOf }) => filter[key].map((value) => (
            <FilterChip
              key={`${key}=${value}`}
              icon={<Icon size={12} />}
              label={label}
              value={nameOf(value)}
              onRemove={() => toggle(key, value)}
            />
          )))}
          <span className="px-1.5 text-xs text-muted-foreground" role="status">
            {t('stockMarket.filteredCount', { shown: shownCount, total: positions.length })}
          </span>
          <button
            type="button"
            onClick={() => onChange(NO_STOCK_FILTER)}
            className="ms-auto inline-flex h-7 cursor-pointer items-center rounded-md px-2 text-[11.5px] font-medium text-muted-foreground transition-colors hover:bg-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            {t('transactions.clearFilters')}
          </button>
        </div>
      )}
    </div>
  )
}

/** One applied filter; a click takes it off. A copy of the transactions bar's
 * chip, so that shared file stays as upstream has it. */
function FilterChip({ icon, label, value, onRemove }: {
  icon: ReactNode
  label: string
  value: string
  onRemove: () => void
}) {
  return (
    <button
      type="button"
      onClick={onRemove}
      className="group inline-flex h-7 shrink-0 items-center gap-1.5 rounded-full border border-border/80 bg-muted/50 ps-2 pe-1.5 text-[11.5px] text-foreground transition-colors hover:border-destructive/40 hover:bg-destructive/5"
    >
      <span className="flex items-center text-muted-foreground group-hover:text-destructive">{icon}</span>
      <span className="text-muted-foreground">{label}:</span>
      <span className="max-w-[140px] truncate font-medium text-foreground">{value}</span>
      <span className="ms-0.5 inline-flex h-4 w-4 items-center justify-center rounded-full text-muted-foreground/70 group-hover:text-destructive">
        <X size={11} />
      </span>
    </button>
  )
}
