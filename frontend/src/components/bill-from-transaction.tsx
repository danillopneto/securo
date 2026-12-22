import { useQuery } from '@tanstack/react-query'

import { BillFormDialog } from '@/components/bill-dialogs'
import { billDraftOf, billsApi } from '@/lib/bills'
import type { Transaction } from '@/types'

/** The bill form, started from the transaction it is opened on. */
export function BillFromTransactionDialog({ transaction, onClose }: {
  transaction: Transaction | null
  onClose: () => void
}) {
  const month = transaction?.date.slice(0, 7) ?? ''
  // The month's bills name the people who can look after one.
  const { data } = useQuery({
    queryKey: ['bills', month],
    queryFn: () => billsApi.list(month),
    enabled: !!transaction,
  })
  return (
    <BillFormDialog
      bill={transaction ? 'new' : null}
      draft={transaction ? billDraftOf(transaction) : null}
      people={data?.people ?? []}
      primaryCurrency={transaction?.currency ?? 'BRL'}
      onClose={onClose}
    />
  )
}
