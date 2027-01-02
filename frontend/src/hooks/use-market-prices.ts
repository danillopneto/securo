import { useEffect, useState } from 'react'
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'

import { MARKET_PRICES_KEY, marketPricesApi } from '@/lib/supermarket-prices'

/** The text once the person stops typing for a moment. */
function useSettled(text: string): string {
  const [settled, setSettled] = useState(text)
  useEffect(() => {
    const timer = setTimeout(() => setSettled(text), 250)
    return () => clearTimeout(timer)
  }, [text])
  return settled
}

export function useMarketOverview(enabled = true) {
  return useQuery({ queryKey: [MARKET_PRICES_KEY, 'overview'], queryFn: marketPricesApi.overview, enabled })
}

/** Searches as the person types. `query` is what `data` answers. */
export function useMarketSearch(text: string, enabled = true) {
  const query = useSettled(text.trim())
  const asked = text.trim().length > 1
  const search = useQuery({
    queryKey: [MARKET_PRICES_KEY, 'search', query],
    queryFn: () => marketPricesApi.search(query),
    enabled: enabled && asked && query.length > 1,
    placeholderData: keepPreviousData,
  })
  return { ...search, asked, isStale: search.isPlaceholderData || query !== text.trim() }
}

export function useSimilarProducts(label: string) {
  return useQuery({
    queryKey: [MARKET_PRICES_KEY, 'similar', label], queryFn: () => marketPricesApi.similar(label), enabled: label.length > 1,
  })
}

export function useMarketProduct(id: string) {
  return useQuery({ queryKey: [MARKET_PRICES_KEY, 'product', id], queryFn: () => marketPricesApi.product(id) })
}

export function useShoppingList() {
  return useQuery({ queryKey: [MARKET_PRICES_KEY, 'list'], queryFn: marketPricesApi.list })
}

export function useListSuggestions(enabled: boolean) {
  return useQuery({ queryKey: [MARKET_PRICES_KEY, 'suggestions'], queryFn: marketPricesApi.suggestions, enabled })
}

/** Puts a product in the shopping list, or takes it out. */
export function useSetListed() {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: marketPricesApi.setListed,
    onError: () => toast.error(t('common.error')),
    onSettled: () => Promise.all(['list', 'suggestions', 'product'].map((part) =>
      queryClient.invalidateQueries({ queryKey: [MARKET_PRICES_KEY, part] }))),
  })
}
