import { useEffect, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'

import { invalidateFinancialQueries } from '@/lib/invalidate-queries'
import { PURCHASE_ITEMS_KEY } from '@/lib/purchase-items'
import { isReceiptReading, RECEIPT_QUEUE_KEY, receiptQueueApi, type ReceiptQueue } from '@/lib/receipt-queue'

/** The queue, asked again every 3 s while a receipt is read. */
export function useReceiptQueue(enabled: boolean) {
  return useQuery({
    queryKey: [RECEIPT_QUEUE_KEY],
    queryFn: receiptQueueApi.list,
    enabled,
    refetchInterval: (query) =>
      (query.state.data as ReceiptQueue | undefined)?.receipts.some(isReceiptReading) ? 3000 : false,
  })
}

/** Linking and undoing change a transaction's files and items too. */
export function useReceiptsChanged() {
  const queryClient = useQueryClient()
  return () => {
    queryClient.invalidateQueries({ queryKey: [RECEIPT_QUEUE_KEY] })
    queryClient.invalidateQueries({ queryKey: [PURCHASE_ITEMS_KEY] })
    queryClient.invalidateQueries({ queryKey: ['attachments'] })
    queryClient.invalidateQueries({ queryKey: ['notifications'] })
    invalidateFinancialQueries(queryClient)
  }
}

/** A photo's address while it is on screen. */
export function useReceiptFileUrl(receiptId: string, position: number | null): string | null {
  const [loaded, setLoaded] = useState<{ key: string; url: string } | null>(null)
  const key = `${receiptId}/${position}`
  useEffect(() => {
    if (position === null) return
    let url: string | null = null
    let gone = false
    receiptQueueApi.fileUrl(receiptId, position).then((created) => {
      if (gone) return URL.revokeObjectURL(created)
      url = created
      setLoaded({ key: `${receiptId}/${position}`, url: created })
    }).catch(() => undefined) // the tile keeps its icon
    return () => {
      gone = true
      if (url) URL.revokeObjectURL(url)
    }
  }, [receiptId, position])
  return loaded?.key === key ? loaded.url : null
}
