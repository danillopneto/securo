import { useEffect, useState } from 'react'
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

/** The address of the photo kept with a check, while it is on screen. Undefined until it is known; null without one. */
export function useKeptPhoto(id: string | null, thumbnail = false): string | null | undefined {
  const [loaded, setLoaded] = useState<{ id: string; url: string | null } | null>(null)
  useEffect(() => {
    if (!id) return
    let url: string | null = null
    let gone = false
    priceCheckApi.photoUrl(id, thumbnail).then((created) => {
      if (gone) return URL.revokeObjectURL(created)
      url = created
      setLoaded({ id, url })
    }).catch(() => { if (!gone) setLoaded({ id, url: null }) }) // the check is as good without it
    return () => {
      gone = true
      if (url) URL.revokeObjectURL(url)
    }
  }, [id, thumbnail])
  if (!id) return null
  return loaded?.id === id ? loaded.url : undefined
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
