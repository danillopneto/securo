import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { CheckIcon, ChevronDownIcon, PlusIcon } from 'lucide-react'

import { Command, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList } from '@/components/ui/command'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { getAssetLabel } from '@/lib/asset-label'
import { cn, normalizeText } from '@/lib/utils'
import type { Asset } from '@/types'

/** One of the workspace's assets, or the code of one it no longer has. */
export function PayoutAssetSelect({ id, assets, ownerOf, value, code, onAsset, onCode }: {
  id: string
  assets: Asset[]
  /** Whose it is, when more than one person could hold the same one. */
  ownerOf: (asset: Asset) => string | null
  value: string | null
  code: string
  onAsset: (asset: Asset) => void
  onCode: (code: string) => void
}) {
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)
  const [search, setSearch] = useState('')
  const typed = search.trim().toUpperCase()
  const selected = assets.find((asset) => asset.id === value)
  const label = selected ? getAssetLabel(selected).primary : code
  const changeOpen = (next: boolean) => {
    setOpen(next)
    if (!next) setSearch('')
  }

  return (
    <Popover open={open} onOpenChange={changeOpen}>
      <PopoverTrigger asChild>
        <button
          id={id}
          type="button"
          role="combobox"
          aria-expanded={open}
          className="flex h-9 w-full items-center justify-between gap-2 rounded-md border border-muted-foreground bg-card px-3 py-2 text-start text-sm shadow-xs transition-colors hover:bg-muted/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          <span className={cn('min-w-0 flex-1 truncate', !label && 'text-muted-foreground')}>
            {label || t('payouts.chooseAsset')}
          </span>
          <ChevronDownIcon className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
        </button>
      </PopoverTrigger>
      <PopoverContent align="start" collisionPadding={8} className="w-[var(--radix-popover-trigger-width)] max-h-[var(--radix-popover-content-available-height)] overflow-hidden p-0">
        <Command
          filter={(item, query, keywords) =>
            // The typed code is always offered.
            item === 'typed-code' || normalizeText((keywords ?? []).join(' ')).includes(normalizeText(query).trim()) ? 1 : 0}
        >
          <CommandInput
            aria-label={t('payouts.searchAsset')}
            placeholder={t('payouts.searchAsset')}
            value={search}
            onValueChange={setSearch}
          />
          <CommandList className="h-60 max-h-[calc(var(--radix-popover-content-available-height)_-_2.5rem)]">
            <CommandEmpty>{t('common.noResults')}</CommandEmpty>
            <CommandGroup>
              {assets.map((asset) => {
                const { primary, secondary } = getAssetLabel(asset)
                const detail = [secondary, ownerOf(asset)].filter(Boolean).join(' · ')
                return (
                  <CommandItem
                    key={asset.id}
                    value={asset.id}
                    keywords={[asset.name, asset.ticker ?? '', primary, detail]}
                    className={cn('cursor-pointer', asset.id === value && 'bg-muted')}
                    onSelect={() => { onAsset(asset); changeOpen(false) }}
                  >
                    <span className="min-w-0 flex-1">
                      <span className="block truncate">{primary}</span>
                      {detail && <span className="block truncate text-xs text-muted-foreground">{detail}</span>}
                    </span>
                    {asset.id === value && <CheckIcon className="size-4 shrink-0" aria-hidden="true" />}
                  </CommandItem>
                )
              })}
              {typed && (
                <CommandItem
                  value="typed-code"
                  className="cursor-pointer"
                  onSelect={() => { onCode(typed); changeOpen(false) }}
                >
                  <PlusIcon className="size-4 shrink-0" aria-hidden="true" />
                  <span className="min-w-0 truncate">{t('payouts.useCode', { code: typed })}</span>
                </CommandItem>
              )}
            </CommandGroup>
          </CommandList>
        </Command>
      </PopoverContent>
    </Popover>
  )
}
