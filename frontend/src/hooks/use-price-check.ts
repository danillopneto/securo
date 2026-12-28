import { useEffect } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'

import {
  isBusy, PRICE_CHECK_KEY, priceCheckApi, RECENT_CHECKS_KEY, SEARCH_KEY_KEY, SEARCH_USAGE_KEY, type PriceCheck,
} from '@/lib/price-check'

/** One check, asked again every 2 s while it is being looked up. */
export function usePriceCheck(id: string | null) {
  const queryClient = useQueryClient()
  const query = useQuery({
    queryKey: [PRICE_CHECK_KEY, id],
    queryFn: () => priceCheckApi.get(id as string),
    enabled: !!id,
    refetchInterval: (current) => (isBusy(current.state.data as PriceCheck | undefined) ? 2000 : false),
  })
  const finished = query.data?.status === 'done' || query.data?.status === 'failed'
  const updated = query.data?.searched_at
  useEffect(() => {
    if (!finished) return
    // It may have spent a search, and is now among the recent ones.
    queryClient.invalidateQueries({ queryKey: [RECENT_CHECKS_KEY] })
    queryClient.invalidateQueries({ queryKey: [SEARCH_USAGE_KEY] })
  }, [finished, id, updated, queryClient])
  return query
}

export function useRecentChecks(enabled: boolean) {
  return useQuery({ queryKey: [RECENT_CHECKS_KEY], queryFn: priceCheckApi.recent, enabled })
}

export function useSearchKey(enabled: boolean) {
  return useQuery({ queryKey: [SEARCH_KEY_KEY], queryFn: priceCheckApi.keyStatus, enabled })
}

export function useSearchesLeft(enabled: boolean) {
  return useQuery({ queryKey: [SEARCH_USAGE_KEY], queryFn: priceCheckApi.usage, enabled })
}
