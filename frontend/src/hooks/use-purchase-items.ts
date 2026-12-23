import { useMemo } from 'react'
import { useQuery } from '@tanstack/react-query'

import { isReading, PURCHASE_ITEMS_KEY, purchaseItemsApi } from '@/lib/purchase-items'

/** Which transactions have items (ADR F0035), for the mark on the list. */
export function usePurchasesWithItems(): Set<string> {
  const { data } = useQuery({
    queryKey: [PURCHASE_ITEMS_KEY],
    queryFn: () => purchaseItemsApi.index(),
    staleTime: 60_000,
  })
  return useMemo(() => new Set(data ?? []), [data])
}

/** One purchase's items, asked again every 2 s while its photos are read. */
export function usePurchaseItems(transactionId: string) {
  return useQuery({
    queryKey: [PURCHASE_ITEMS_KEY, transactionId],
    queryFn: () => purchaseItemsApi.get(transactionId),
    refetchInterval: (query) => (isReading(query.state.data) ? 2000 : false),
  })
}
