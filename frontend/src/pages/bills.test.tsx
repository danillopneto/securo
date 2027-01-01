import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient } from '@tanstack/react-query'

import BillsPage from '@/pages/bills'
import { rememberPeople, rememberSources, rememberedPeople, rememberedSources } from '@/lib/bills'
import { renderWithProviders, t } from '@/test/utils'

const { client, workspace, payees } = vi.hoisted(() => ({
  client: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() },
  workspace: { canWrite: true, hasModule: () => true },
  payees: { list: vi.fn() },
}))

vi.mock('@/lib/api', () => ({ default: client, payees }))
vi.mock('@/hooks/use-display-locale', () => ({
  useDisplayLocale: () => 'en-US',
  useDateLocale: () => 'en-US',
  useDisplayLocaleSettled: () => true,
}))
vi.mock('@/hooks/use-privacy-mode', () => ({ usePrivacyMode: () => ({ mask: (value: string) => value }) }))
vi.mock('@/contexts/auth-context', () => ({
  useAuth: () => ({ user: { id: 'ana', preferences: { currency_display: 'BRL' } } }),
}))
vi.mock('@/contexts/workspace-context', async () => {
  const { createContext } = await import('react')
  return { useWorkspace: () => workspace, WorkspaceContext: createContext(null) }
})

const WATER = {
  key: 'r:rec-1:2026-03-10',
  source: 'recurring',
  recurring_id: 'rec-1',
  bill_id: null,
  description: 'Water bill',
  payee_id: 'p-saneago',
  payee_name: 'Saneago',
  direction: 'pay',
  due_date: '2026-03-10',
  amount: '120.00',
  currency: 'BRL',
  paid_amount: '20.00',
  remaining: '100.00',
  status: 'partial',
  overdue: true,
  responsible_user_id: 'ana',
  account_id: null,
  category_id: null,
  notes: null,
  installment_number: null,
  installment_total: null,
  card_open: false,
  on_card: null,
  payments: [{
    id: 'pay-1', transaction_id: null, transaction_description: null,
    amount: '20.00', paid_on: '2026-03-05', automatic: false,
  }],
}
const RENT = {
  ...WATER,
  key: 'b:bill-2',
  source: 'one_off',
  recurring_id: null,
  bill_id: 'bill-2',
  description: 'Rent from Bia',
  payee_id: 'p-bia',
  payee_name: 'Bia',
  direction: 'receive',
  amount: '900.00',
  paid_amount: '0',
  remaining: '900.00',
  status: 'open',
  overdue: false,
  responsible_user_id: null,
  payments: [],
}
const LIST = {
  month: '2026-03-01',
  items: [WATER, RENT],
  totals: [{ currency: 'BRL', to_pay: '120.00', paid: '20.00', to_receive: '900.00', received: '0' }],
  overdue_count: 1,
  people: [{ user_id: 'ana', name: 'Ana' }, { user_id: 'bia', name: 'Bia' }],
}

beforeEach(() => {
  vi.clearAllMocks()
  workspace.canWrite = true
  client.get.mockImplementation((url: string) =>
    Promise.resolve({ data: url === '/bills' ? LIST : [] }))
  client.post.mockResolvedValue({ data: {} })
  client.put.mockResolvedValue({ data: {} })
  client.delete.mockResolvedValue({ data: {} })
  payees.list.mockResolvedValue([
    { id: 'p-saneago', name: 'Saneago' }, { id: 'p-bia', name: 'Bia' }, { id: 'p-mom', name: 'Mãe' },
  ])
})

describe('BillsPage', () => {
  it('lists the month with what is left and what is late', async () => {
    renderWithProviders(<BillsPage />)
    expect(await screen.findByText('Water bill')).toBeInTheDocument()
    expect(screen.getByText('Rent from Bia')).toBeInTheDocument()
    expect(screen.getByText(t('bills.status.overdue'), { selector: 'span' })).toBeInTheDocument()
    expect(screen.getByText(t('bills.left', { amount: 'R$100.00' }))).toBeInTheDocument()
    // The card shows what is still to pay this month.
    expect(screen.getByText(t('bills.summary.paidOf', { done: 'R$20.00', total: 'R$120.00' }))).toBeInTheDocument()
  })

  it('narrows to bills to receive', async () => {
    const user = userEvent.setup()
    renderWithProviders(<BillsPage />)
    await screen.findByText('Water bill')
    await user.click(screen.getByRole('tab', { name: t('bills.filter.receive') }))
    expect(screen.queryByText('Water bill')).not.toBeInTheDocument()
    expect(screen.getByText('Rent from Bia')).toBeInTheDocument()
  })

  it('names the other side of a recurring bill with a payee', async () => {
    const user = userEvent.setup()
    renderWithProviders(<BillsPage />)
    await screen.findByText('Water bill')
    await user.click(screen.getByRole('button', { name: t('bills.actionsFor', { name: 'Water bill' }) }))
    await user.click(await screen.findByRole('menuitem', { name: t('bills.detail.title') }))
    await user.click(await screen.findByRole('button', { name: new RegExp(t('bills.form.toWhom')) }))
    await user.click(await screen.findByRole('option', { name: 'Mãe' }))
    await user.click(screen.getByRole('button', { name: t('common.save') }))
    await waitFor(() => expect(client.put).toHaveBeenCalledWith('/bills/recurring/rec-1', {
      payee_id: 'p-mom', responsible_user_id: 'ana', installment: null,
    }))
  })

  it('shows which installment is due', async () => {
    client.get.mockImplementation((url: string) => Promise.resolve({
      data: url === '/bills'
        ? { ...LIST, items: [{ ...WATER, installment_number: 4, installment_total: 12 }, RENT] }
        : [],
    }))
    renderWithProviders(<BillsPage />)
    expect(await screen.findByText('04/12')).toBeInTheDocument()
    expect(screen.getAllByText(t('bills.installment.badge'))).toHaveLength(1)
  })

  it('lists a card bill with a way to its card and no actions', async () => {
    const NUBANK = {
      ...RENT, key: 'c:card-1:2026-03-12', source: 'card', bill_id: null, description: 'Nubank',
      payee_id: null, payee_name: null, direction: 'pay', account_id: 'card-1', due_date: '2026-03-12',
      card_open: true, responsible_user_id: 'ana',
    }
    client.get.mockImplementation((url: string) => Promise.resolve({
      data: url === '/bills' ? { ...LIST, items: [WATER, NUBANK] } : [],
    }))
    renderWithProviders(<BillsPage />)
    expect(await screen.findByRole('link', { name: 'Nubank' })).toHaveAttribute('href', '/accounts/card-1')
    expect(screen.getByText(t('bills.card.open'))).toBeInTheDocument()
    expect(screen.getByText(new RegExp(t('bills.card.kind')))).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: t('bills.actionsFor', { name: 'Nubank' }) })).not.toBeInTheDocument()
  })

  it('names the card a recurring bill is charged on', async () => {
    client.get.mockImplementation((url: string) => Promise.resolve({
      data: url === '/bills' ? { ...LIST, items: [{ ...WATER, on_card: 'Nubank' }, RENT] } : [],
    }))
    renderWithProviders(<BillsPage />)
    expect(await screen.findByText(new RegExp(t('bills.card.onCard', { name: 'Nubank' })))).toBeInTheDocument()
  })

  it('numbers a recurring bill from the installment shown', async () => {
    const user = userEvent.setup()
    renderWithProviders(<BillsPage />)
    await screen.findByText('Water bill')
    await user.click(screen.getByRole('button', { name: t('bills.actionsFor', { name: 'Water bill' }) }))
    await user.click(await screen.findByRole('menuitem', { name: t('bills.detail.title') }))
    await user.type(await screen.findByLabelText(t('bills.installment.number')), '37')
    await user.type(screen.getByLabelText(t('bills.installment.total')), '35')
    expect(screen.getByText(t('bills.installment.invalid'))).toBeInTheDocument()
    expect(screen.getByRole('button', { name: t('common.save') })).toBeDisabled()
    await user.clear(screen.getByLabelText(t('bills.installment.total')))
    await user.type(screen.getByLabelText(t('bills.installment.total')), '350')
    await user.click(screen.getByRole('button', { name: t('common.save') }))
    await waitFor(() => expect(client.put).toHaveBeenCalledWith('/bills/recurring/rec-1', {
      payee_id: 'p-saneago',
      responsible_user_id: 'ana',
      installment: { due_date: '2026-03-10', number: 37, total: 350 },
    }))
  })

  it('marks a bill paid by hand for what is still owed', async () => {
    const user = userEvent.setup()
    renderWithProviders(<BillsPage />)
    await screen.findByText('Water bill')
    await user.click(screen.getByRole('button', { name: t('bills.actionsFor', { name: 'Water bill' }) }))
    await user.click(await screen.findByRole('menuitem', { name: t('bills.markPaid') }))
    await user.click(await screen.findByRole('button', { name: t('bills.pay.submit') }))
    await waitFor(() => expect(client.post).toHaveBeenCalledWith('/bills/payments', expect.objectContaining({
      allocations: [{ recurring_id: 'rec-1', due_date: '2026-03-10', amount: '100.00' }],
    })))
  })

  // Money keeps two decimals: a third is a typo to point at, not a cent to round away.
  it('says when the amount paid does not read, and holds the payment', async () => {
    const user = userEvent.setup()
    renderWithProviders(<BillsPage />)
    await screen.findByText('Water bill')
    await user.click(screen.getByRole('button', { name: t('bills.actionsFor', { name: 'Water bill' }) }))
    await user.click(await screen.findByRole('menuitem', { name: t('bills.markPaid') }))
    const amount = await screen.findByLabelText(t('bills.pay.amount'))
    await user.clear(amount)
    await user.type(amount, '99.999')

    expect(amount).toHaveAttribute('aria-invalid', 'true')
    expect(amount).toHaveAccessibleDescription(t('common.invalidAmount', { example: '1234.50' }))
    expect(screen.getByRole('button', { name: t('bills.pay.submit') })).toBeDisabled()
  })

  it('says received, not paid, for money that comes in', async () => {
    const received = { ...RENT, status: 'paid', paid_amount: '900.00', remaining: '0' }
    client.get.mockImplementation((url: string) =>
      Promise.resolve({ data: url === '/bills' ? { ...LIST, items: [WATER, received] } : [] }))
    renderWithProviders(<BillsPage />)
    expect(await screen.findByText(t('bills.status.paid_receive'), { selector: 'span' })).toBeInTheDocument()
    expect(screen.queryByText(t('bills.status.paid'), { selector: 'span' })).not.toBeInTheDocument()
  })

  it('offers to mark money that comes in as received', async () => {
    const user = userEvent.setup()
    renderWithProviders(<BillsPage />)
    await screen.findByText('Rent from Bia')
    await user.click(screen.getByRole('button', { name: t('bills.actionsFor', { name: 'Rent from Bia' }) }))
    await user.click(await screen.findByRole('menuitem', { name: t('bills.markPaid_receive') }))
    expect(await screen.findByLabelText(t('bills.pay.amount_receive'))).toBeInTheDocument()
  })

  it('reads the bills again on every visit, whatever the app keeps cached', async () => {
    // As in App.tsx: five minutes before a query counts as stale.
    const queryClient = new QueryClient({ defaultOptions: { queries: { staleTime: 5 * 60 * 1000, retry: false } } })
    const listed = () => client.get.mock.calls.filter(([url]) => url === '/bills').length
    const first = renderWithProviders(<BillsPage />, { queryClient })
    await screen.findByText('Water bill')
    first.unmount()
    renderWithProviders(<BillsPage />, { queryClient })
    await waitFor(() => expect(listed()).toBe(2))
  })

  it('signs and colours what goes out and what comes in', async () => {
    renderWithProviders(<BillsPage />)
    await screen.findByText('Water bill')
    const amount = (text: string) => screen.getAllByText((_, el) => el?.tagName === 'SPAN' && el.textContent === text)
    // The rows: the water bill goes out, the rent comes in.
    expect(amount('−R$120.00')[0].className).toContain('text-rose-700')
    // The rent's row and the card still to receive.
    expect(amount('+R$900.00')).toHaveLength(2)
    amount('+R$900.00').forEach((el) => expect(el.className).toContain('text-emerald-700'))
    // The card still to pay.
    expect(amount('−R$100.00')[0].className).toContain('text-rose-700')
  })

  it('undoes a payment made by hand', async () => {
    const user = userEvent.setup()
    renderWithProviders(<BillsPage />)
    await screen.findByText('Water bill')
    await user.click(screen.getByRole('button', { name: t('bills.undoPayment') }))
    await waitFor(() => expect(client.delete).toHaveBeenCalledWith('/bills/payments/pay-1'))
  })

  it('hides every action from a viewer', async () => {
    workspace.canWrite = false
    renderWithProviders(<BillsPage />)
    await screen.findByText('Water bill')
    expect(screen.queryByRole('button', { name: t('bills.add') })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: t('bills.undoPayment') })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: t('bills.actionsFor', { name: 'Water bill' }) })).not.toBeInTheDocument()
  })
})

const PAPAI = {
  ...RENT,
  key: 'c:rcv-1:2027-01-08:card-uv',
  source: 'category',
  bill_id: null,
  receivable_id: 'rcv-1',
  description: 'Papai (Nelson)',
  payee_id: 'p-pai',
  payee_name: 'Pai',
  due_date: '2026-03-08',
  amount: '140.00',
  remaining: '140.00',
  account_id: 'card-uv',
  card_name: 'Ultravioleta',
  period_open: true,
  parts: [
    {
      transaction_id: 'tx-jim', date: '2026-02-21', description: 'Jim.Com* Pauliana 3/10', amount: '100.00',
      account_id: 'card-uv', pending: false, installment_number: 3, installment_total: 10, left_out: null, left_out_name: null,
    },
    {
      transaction_id: 'tx-gab', date: '2026-02-23', description: 'Gabrielle', amount: '40.00',
      account_id: 'card-uv', pending: true, installment_number: null, installment_total: null, left_out: null, left_out_name: null,
    },
    {
      transaction_id: 'tx-amz', date: '2026-02-24', description: 'Amazon 2/2', amount: '39.45',
      account_id: 'card-uv', pending: false, installment_number: 2, installment_total: 2,
      left_out: 'recurring', left_out_name: 'Amazon (Pai)',
    },
  ],
}

describe('BillsPage, a category owed back', () => {
  beforeEach(() => {
    client.get.mockImplementation((url: string) =>
      Promise.resolve({ data: url === '/bills' ? { ...LIST, items: [WATER, PAPAI] } : [] }))
  })

  it('names who owes it, the card and how many purchases it sums', async () => {
    renderWithProviders(<BillsPage />)
    const toggle = await screen.findByRole('button', {
      name: t('bills.category.expand', { name: 'Pai · Papai (Nelson)' }),
    })
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    expect(screen.getByText(new RegExp(t('bills.category.purchases', { count: 2 })))).toBeInTheDocument()
    expect(screen.getByText(new RegExp(t('bills.card.onCard', { name: 'Ultravioleta' })))).toBeInTheDocument()
    expect(screen.getByText(t('bills.category.open'))).toBeInTheDocument()
  })

  it('opens to its purchases, each a way to its transaction, the recurring one set apart', async () => {
    const user = userEvent.setup()
    renderWithProviders(<BillsPage />)
    await user.click(await screen.findByRole('button', { name: t('bills.category.expand', { name: 'Pai · Papai (Nelson)' }) }))
    expect(screen.getByRole('button', { name: t('bills.category.collapse', { name: 'Pai · Papai (Nelson)' }) }))
      .toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByRole('link', { name: 'Jim.Com* Pauliana 3/10' })).toHaveAttribute(
      'href', '/transactions?account_id=card-uv&from=2026-02-21&to=2026-02-21&highlight=tx-jim',
    )
    expect(screen.getByText('3/10')).toBeInTheDocument()
    expect(screen.getByText(t('bills.category.leftOut', { name: 'Amazon (Pai)' }))).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Amazon 2/2' })).toHaveClass('line-through')
  })

  // jsdom lays nothing out: this holds the classes that give a phone's row its width.
  it('gives the details and each purchase name the whole width on a phone', async () => {
    const user = userEvent.setup()
    renderWithProviders(<BillsPage />)
    const toggle = await screen.findByRole('button', { name: t('bills.category.expand', { name: 'Pai · Papai (Nelson)' }) })
    await user.click(toggle)
    const row = toggle.closest('li')
    expect(row).toHaveClass('flex-wrap', 'sm:flex-nowrap')
    expect(toggle.parentElement?.parentElement).toHaveClass('order-last', 'basis-full', 'sm:flex-1')
    const purchase = screen.getByRole('link', { name: 'Jim.Com* Pauliana 3/10' })
    expect(purchase).toHaveClass('order-first', 'basis-full', 'sm:flex-1')
    expect(purchase.parentElement).toHaveClass('flex-wrap', 'sm:flex-nowrap')
  })

  it('marks the month received from inside the line', async () => {
    const user = userEvent.setup()
    renderWithProviders(<BillsPage />)
    await user.click(await screen.findByRole('button', { name: t('bills.category.expand', { name: 'Pai · Papai (Nelson)' }) }))
    await user.click(screen.getByRole('button', { name: t('bills.markPaid', { context: 'receive' }) }))
    await user.click(await screen.findByRole('button', { name: t('bills.pay.submit', { context: 'receive' }) }))
    await waitFor(() => expect(client.post).toHaveBeenCalledWith('/bills/payments', expect.objectContaining({
      allocations: [{ receivable_id: 'rcv-1', due_date: '2026-03-08', account_id: 'card-uv', amount: '140.00' }],
    })))
  })

  it('sends to Categories instead of editing or deleting it', async () => {
    const user = userEvent.setup()
    renderWithProviders(<BillsPage />)
    await user.click(await screen.findByRole('button', { name: t('bills.actionsFor', { name: 'Papai (Nelson)' }) }))
    expect(await screen.findByRole('menuitem', { name: t('bills.category.settings') })).toHaveAttribute('href', '/categories')
    expect(screen.queryByRole('menuitem', { name: t('bills.delete') })).not.toBeInTheDocument()
  })
})

describe('BillsPage filters', () => {
  it('searches and keeps the search in the address', async () => {
    const user = userEvent.setup()
    renderWithProviders(<BillsPage />)
    await screen.findByText('Water bill')
    await user.type(screen.getByPlaceholderText(t('bills.filters.search')), 'saneago')
    expect(screen.queryByText('Rent from Bia')).not.toBeInTheDocument()
    expect(screen.getByText('Water bill')).toBeInTheDocument()
  })

  it('reads the filters from the address', async () => {
    renderWithProviders(<BillsPage />, { route: '/bills?status=open&payee=p-bia' })
    expect(await screen.findByText('Rent from Bia')).toBeInTheDocument()
    expect(screen.queryByText('Water bill')).not.toBeInTheDocument()
    // The cards follow the filters: only Bia's rent is left to receive.
    expect(screen.getByText(t('bills.summary.receivedOf', { done: 'R$0.00', total: 'R$900.00' }))).toBeInTheDocument()
    expect(screen.getByText(t('bills.summary.paidOf', { done: 'R$0.00', total: 'R$0.00' }))).toBeInTheDocument()
  })

  it('says when nothing matches', async () => {
    renderWithProviders(<BillsPage />, { route: '/bills?q=nothing-like-this' })
    expect(await screen.findByText(t('bills.filters.noMatch'))).toBeInTheDocument()
  })

  describe('by where a bill comes from', () => {
    const NUBANK = {
      ...RENT, key: 'c:card-1:2026-03-12', source: 'card', bill_id: null, description: 'Nubank',
      payee_id: null, payee_name: null, direction: 'pay', account_id: 'card-1', due_date: '2026-03-12',
      amount: '500.00', remaining: '500.00',
    }
    beforeEach(() => {
      localStorage.clear()
      client.get.mockImplementation((url: string) => Promise.resolve({
        data: url === '/bills' ? { ...LIST, items: [WATER, RENT, NUBANK] } : [],
      }))
    })
    afterEach(() => localStorage.clear())

    it('hides card bills, out of the totals too, and remembers it on the next visit', async () => {
      const { user, unmount } = renderWithProviders(<BillsPage />)
      expect(await screen.findByText('Nubank')).toBeInTheDocument()
      await user.click(screen.getByRole('button', { name: t('stockMarket.filters') }))
      await user.click(await screen.findByRole('menuitem', { name: t('bills.filters.source') }))
      await user.click(await screen.findByRole('menuitemcheckbox', { name: t('bills.recurring') }))
      await user.click(screen.getByRole('menuitemcheckbox', { name: t('bills.oneOff') }))
      await waitFor(() => expect(screen.queryByText('Nubank')).not.toBeInTheDocument())
      expect(screen.getByText(t('bills.summary.paidOf', { done: 'R$20.00', total: 'R$120.00' }))).toBeInTheDocument()
      unmount()

      renderWithProviders(<BillsPage />)
      expect(await screen.findByText('Water bill')).toBeInTheDocument()
      expect(screen.queryByText('Nubank')).not.toBeInTheDocument()
    })

    it('lets a link that names its sources win over the last visit', async () => {
      localStorage.setItem('securo:bills:sources', '["recurring"]')
      renderWithProviders(<BillsPage />, { route: '/bills?source=card' })
      expect(await screen.findByText('Nubank')).toBeInTheDocument()
      expect(screen.queryByText('Water bill')).not.toBeInTheDocument()
    })

    it('shows every source again once the filters are cleared', async () => {
      localStorage.setItem('securo:bills:sources', '["recurring"]')
      const { user } = renderWithProviders(<BillsPage />)
      expect(await screen.findByText('Water bill')).toBeInTheDocument()
      expect(screen.queryByText('Nubank')).not.toBeInTheDocument()
      await user.click(screen.getByRole('button', { name: t('transactions.clearFilters') }))
      expect(await screen.findByText('Nubank')).toBeInTheDocument()
      expect(localStorage.getItem('securo:bills:sources')).toBeNull()
    })
  })

  describe('by who looks after a bill', () => {
    beforeEach(() => localStorage.clear())
    afterEach(() => localStorage.clear())

    it('remembers the people chosen on the next visit', async () => {
      const { user, unmount } = renderWithProviders(<BillsPage />)
      expect(await screen.findByText('Rent from Bia')).toBeInTheDocument()
      await user.click(screen.getByRole('button', { name: t('stockMarket.filters') }))
      await user.click(await screen.findByRole('menuitem', { name: t('bills.filters.responsible') }))
      await user.click(await screen.findByRole('menuitemcheckbox', { name: 'Ana' }))
      await waitFor(() => expect(screen.queryByText('Rent from Bia')).not.toBeInTheDocument())
      unmount()

      renderWithProviders(<BillsPage />)
      expect(await screen.findByText('Water bill')).toBeInTheDocument()
      expect(screen.queryByText('Rent from Bia')).not.toBeInTheDocument()
    })

    it('lets a link that names people win, and forgets the choice once the filters are cleared', async () => {
      rememberPeople(undefined, ['ana'])
      const first = renderWithProviders(<BillsPage />, { route: '/bills?who=__nobody__' })
      expect(await screen.findByText('Rent from Bia')).toBeInTheDocument()
      expect(screen.queryByText('Water bill')).not.toBeInTheDocument()
      first.unmount()

      const { user } = renderWithProviders(<BillsPage />)
      expect(await screen.findByText('Water bill')).toBeInTheDocument()
      await user.click(screen.getByRole('button', { name: t('transactions.clearFilters') }))
      expect(await screen.findByText('Rent from Bia')).toBeInTheDocument()
      expect(rememberedPeople(undefined)).toEqual([])
    })
  })

  it('asks the API for the month in the address', async () => {
    renderWithProviders(<BillsPage />, { route: '/bills?month=2026-01' })
    await waitFor(() => expect(client.get).toHaveBeenCalledWith('/bills', expect.objectContaining({
      params: expect.objectContaining({ month: '2026-01-01' }),
    })))
  })
})

describe('rememberedSources', () => {
  beforeEach(() => localStorage.clear())

  it('keeps the last choice and forgets an empty one', () => {
    expect(rememberedSources()).toEqual([])
    rememberSources(['recurring', 'one_off'])
    expect(rememberedSources()).toEqual(['recurring', 'one_off'])
    rememberSources([])
    expect(rememberedSources()).toEqual([])
  })

  it('drops what it cannot read', () => {
    localStorage.setItem('securo:bills:sources', '["card","nonsense"]')
    expect(rememberedSources()).toEqual(['card'])
    localStorage.setItem('securo:bills:sources', 'not json')
    expect(rememberedSources()).toEqual([])
  })
})

describe('rememberedPeople', () => {
  beforeEach(() => localStorage.clear())

  it('keeps each workspace choice apart and drops what it cannot read', () => {
    rememberPeople('ws-1', ['ana'])
    expect(rememberedPeople('ws-1')).toEqual(['ana'])
    expect(rememberedPeople('ws-2')).toEqual([])
    localStorage.setItem('securo:bills:who:ws-2', 'not json')
    expect(rememberedPeople('ws-2')).toEqual([])
    rememberPeople('ws-1', [])
    expect(rememberedPeople('ws-1')).toEqual([])
  })
})
