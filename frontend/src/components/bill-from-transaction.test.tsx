import { beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'

import { BillFromTransactionDialog } from '@/components/bill-from-transaction'
import { billDraftOf } from '@/lib/bills'
import { MobileTransactionRow } from '@/components/mobile-transaction-row'
import { renderWithProviders, t } from '@/test/utils'
import type { Transaction } from '@/types'

const { client, payees } = vi.hoisted(() => ({
  client: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() },
  payees: { list: vi.fn() },
}))

vi.mock('@/lib/api', () => ({ default: client, payees }))
vi.mock('@/hooks/use-display-locale', () => ({
  useDisplayLocale: () => 'en-US',
  useDateLocale: () => 'en-US',
  useDisplayLocaleSettled: () => true,
}))
vi.mock('@/hooks/use-privacy-mode', () => ({ usePrivacyMode: () => ({ mask: (value: string) => value }) }))
vi.mock('@/contexts/workspace-context', async () => {
  const { createContext } = await import('react')
  return { useWorkspace: () => ({ canWrite: true, hasModule: () => true }), WorkspaceContext: createContext(null) }
})

const IFOOD = {
  id: 'tx-1',
  account_id: 'card-1',
  category_id: 'cat-papai',
  description: 'iFood',
  amount: -42.5,
  currency: 'BRL',
  date: '2026-12-11',
  type: 'debit',
  status: 'posted',
  payee: 'iFood',
  payee_id: 'p-ifood',
  transfer_pair_id: null,
} as unknown as Transaction

beforeEach(() => {
  vi.clearAllMocks()
  client.get.mockImplementation((url: string) => Promise.resolve({
    data: url === '/bills'
      ? { month: '2026-12-01', items: [], totals: [], overdue_count: 0, people: [{ user_id: 'ana', name: 'Ana' }] }
      : [],
  }))
  client.post.mockImplementation((url: string) => Promise.resolve({ data: url === '/bills' ? { id: 'bill-9' } : [] }))
  payees.list.mockResolvedValue([{ id: 'p-ifood', name: 'iFood' }])
})

describe('billDraftOf', () => {
  it('fills a bill from the transaction', () => {
    expect(billDraftOf(IFOOD)).toEqual({
      description: 'iFood', payee_id: 'p-ifood', direction: 'pay', amount: '42.50', currency: 'BRL',
      due_date: '2026-12-11', account_id: 'card-1', category_id: 'cat-papai', transaction_id: 'tx-1',
    })
  })

  it('makes money that came in a bill to receive', () => {
    expect(billDraftOf({ ...IFOOD, type: 'credit', amount: 42.5 } as Transaction).direction).toBe('receive')
  })
})

describe('BillFromTransactionDialog', () => {
  it('saves the bill and pays it with the transaction', async () => {
    const onClose = vi.fn()
    const { user } = renderWithProviders(<BillFromTransactionDialog transaction={IFOOD} onClose={onClose} />)
    expect(await screen.findByRole('heading', { name: t('bills.fromTransaction.title') })).toBeInTheDocument()
    expect(screen.getByLabelText(t('bills.form.description'))).toHaveValue('iFood')
    expect(screen.getByLabelText(t('bills.form.amount'))).toHaveValue('42.50')
    const paid = screen.getByRole('checkbox', { name: t('bills.fromTransaction.paidByIt') })
    expect(paid).toBeChecked()

    await user.click(screen.getByRole('button', { name: t('common.save') }))
    await waitFor(() => expect(onClose).toHaveBeenCalled())
    expect(client.post).toHaveBeenCalledWith('/bills', expect.objectContaining({
      description: 'iFood', direction: 'pay', amount: '42.50', due_date: '2026-12-11',
      payee_id: 'p-ifood', account_id: 'card-1', category_id: 'cat-papai',
    }))
    expect(client.post).toHaveBeenCalledWith('/bills/payments', {
      transaction_id: 'tx-1', paid_on: undefined, allocations: [{ bill_id: 'bill-9', amount: undefined }],
    })
  })

  it('leaves the bill open when it is not paid by the transaction', async () => {
    const onClose = vi.fn()
    const { user } = renderWithProviders(<BillFromTransactionDialog transaction={IFOOD} onClose={onClose} />)
    await user.click(await screen.findByRole('checkbox', { name: t('bills.fromTransaction.paidByIt') }))
    await user.click(screen.getByRole('button', { name: t('common.save') }))
    await waitFor(() => expect(onClose).toHaveBeenCalled())
    expect(client.post).toHaveBeenCalledTimes(1)
    expect(client.post).toHaveBeenCalledWith('/bills', expect.anything())
  })

  it('says received for money that came in', async () => {
    renderWithProviders(
      <BillFromTransactionDialog transaction={{ ...IFOOD, type: 'credit', amount: 42.5 } as Transaction} onClose={() => {}} />,
    )
    expect(await screen.findByRole('checkbox', {
      name: t('bills.fromTransaction.paidByIt', { context: 'receive' }),
    })).toBeChecked()
  })

  it('shows nothing without a transaction', () => {
    renderWithProviders(<BillFromTransactionDialog transaction={null} onClose={() => {}} />)
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })
})

describe('MobileTransactionRow', () => {
  const row = (onMakeBill?: (tx: Transaction) => void) => (
    <MobileTransactionRow
      tx={{ ...IFOOD, amount_primary: -42.5 } as Transaction}
      account={undefined}
      groupName={undefined}
      selected={false}
      selectable={false}
      canWrite
      highlighted={false}
      locale="en"
      userCurrency="BRL"
      onSelect={() => {}}
      onClick={() => {}}
      onMakeBill={onMakeBill}
    />
  )

  it('offers a one-off bill from the row', async () => {
    const onMakeBill = vi.fn()
    const { user } = renderWithProviders(row(onMakeBill))
    await user.click(screen.getByRole('button', { name: t('bills.fromTransaction.action') }))
    expect(onMakeBill).toHaveBeenCalledWith(expect.objectContaining({ id: 'tx-1' }))
  })

  it('offers nothing when the page does not', () => {
    renderWithProviders(row())
    expect(screen.queryByRole('button', { name: t('bills.fromTransaction.action') })).not.toBeInTheDocument()
  })
})
