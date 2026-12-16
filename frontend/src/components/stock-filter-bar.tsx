import { Coins, Landmark, Layers, Tag } from 'lucide-react'
import { useTranslation } from 'react-i18next'

import { FilterBar } from '@/components/filter-bar'
import { useDisplayLocale } from '@/hooks/use-display-locale'
import {
  NO_STOCK_FILTER, stockFilterOptions, type HoldingLike, type StockFilter, type StockFilterKey,
} from '@/lib/stock-market'

/** The filter bar of the pages that list holdings. */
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
  const itself = (value: string) => value
  const section = (key: StockFilterKey, label: string, Icon: typeof Tag, nameOf: (value: string) => string) => ({
    key,
    label,
    Icon,
    options: stockFilterOptions(positions, key)
      .map((value) => ({ value, name: nameOf(value) }))
      .sort((a, b) => a.name.localeCompare(b.name, locale)),
    chosen: filter[key],
    onChange: (chosen: string[]) => onChange({ ...filter, [key]: chosen }),
  })

  return (
    <FilterBar
      search={filter.search}
      onSearch={(search) => onChange({ ...filter, search })}
      searchPlaceholder={t('stockMarket.searchPlaceholder')}
      sections={[
        section('class', t('investments.colClass'), Layers, nameOfClass ?? itself),
        section('type', t('assets.type'), Tag, typeName),
        section('wallet', t('stockMarket.colWallet'), Landmark, itself),
        section('currency', t('assets.currency'), Coins, itself),
      ]}
      count={t('stockMarket.filteredCount', { shown: shownCount, total: positions.length })}
      onClear={() => onChange(NO_STOCK_FILTER)}
    />
  )
}
