import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, screen, waitFor, within } from '@testing-library/react'

import ReceiptsPage from '@/pages/receipts'
import type { QueuedReceipt, ReceiptCandidate } from '@/lib/receipt-queue'
import { renderWithProviders } from '@/test/utils'

const { client, reader, toast, workspace } = vi.hoisted(() => ({
  client: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() },
  reader: { available: true, enabled: true, status: { enabled: true, vision: 'yes' }, isLoading: false },
  toast: { success: vi.fn(), error: vi.fn() },
  workspace: { canWrite: true, hasModule: () => true },
}))

vi.mock('sonner', () => ({ toast }))
vi.mock('@/lib/api', () => ({
  default: client,
  accounts: { list: vi.fn(async () => [{ id: 'acc-1', name: 'Card', is_closed: false }, { id: 'acc-2', name: 'Old', is_closed: true }]) },
  categories: { list: vi.fn(async () => []) },
  categoryGroups: { list: vi.fn(async () => []) },
}))
vi.mock('@/hooks/use-document-extraction', async (original) => ({
  ...(await original<typeof import('@/hooks/use-document-extraction')>()),
  useDocumentAiStatus: () => reader,
}))
vi.mock('@/hooks/use-display-locale', () => ({
  useDisplayLocale: () => 'en-US',
  useDateLocale: () => 'en-US',
  useDisplayLocaleSettled: () => true,
  useDisplayLocaleFailed: () => false,
}))
vi.mock('@/hooks/use-privacy-mode', () => ({ usePrivacyMode: () => ({ mask: (value: string) => value }) }))
vi.mock('@/contexts/workspace-context', async () => {
  const { createContext } = await import('react')
  return { useWorkspace: () => workspace, WorkspaceContext: createContext(null) }
})

function candidate(over: Partial<ReceiptCandidate> = {}): ReceiptCandidate {
  return {
    transaction_id: 'tx-1', date: '2026-03-10', description: 'GIRASSOL', amount: '38.88', currency: 'BRL',
    type: 'debit', account_name: 'Card', attachments: 0, confirmed: true, installments: null, ...over,
  }
}

const ITEMS = {
  items: [
    { description: 'ARROZ 5KG', quantity: '1.000', unit: 'UN', unit_price: '27.9000', amount: '27.90' },
    { description: 'LEITE 1L', quantity: '2.000', unit: 'UN', unit_price: '5.4900', amount: '10.98' },
  ],
  currency: 'BRL', total: '38.88', discount: '0', extra: '0',
}

function receipt(over: Partial<QueuedReceipt> = {}): QueuedReceipt {
  return {
    id: 'r-1', status: 'waiting', reason: null, error_code: null,
    files: [{ name: 'cupom.jpg', content_type: 'image/jpeg', size: 10 }],
    merchant: 'Girassol', purchased_on: '2026-03-10', total: '38.88', currency: 'BRL', kind: 'purchase',
    card_digits: null, item_count: 2, items: ITEMS, candidates: [], transaction: null, linked_by: null, linked_at: null,
    items_state: null, created_at: '2026-03-10T12:00:00Z', ...over,
  }
}

function serve(receipts: QueuedReceipt[], found: ReceiptCandidate[] = []) {
  client.get.mockImplementation(async (url: string) => {
    if (url === '/receipt-queue') return { data: { receipts, max_photos: 10 } }
    if (url.endsWith('/candidates')) return { data: found }
    if (url.includes('/files/')) return { data: new Blob(['x']) }
    throw new Error(`unexpected ${url}`)
  })
}

const refusal = (code: string, status = 409) => ({ response: { status, data: { detail: { code } } } })
const photo = (name: string, type = 'image/jpeg') => new File(['x'], name, { type })

beforeEach(() => {
  vi.clearAllMocks()
  workspace.canWrite = true
  Object.assign(reader, { enabled: true, status: { enabled: true, vision: 'yes' } })
  URL.createObjectURL = vi.fn(() => 'blob:photo')
  URL.revokeObjectURL = vi.fn()
  client.post.mockResolvedValue({ data: receipt() })
  client.delete.mockResolvedValue({})
})

describe('the receipts screen', () => {
  it('puts what needs the person first, and what was attached on its own tab', async () => {
    serve([
      receipt({ id: 'w' }),
      receipt({ id: 'l', status: 'linked', linked_by: 'auto', transaction: candidate(), items_state: 'saved' }),
      receipt({ id: 'f', status: 'failed', error_code: 'not_a_receipt', merchant: null }),
    ])
    const { user } = renderWithProviders(<ReceiptsPage />)
    await screen.findByRole('heading', { name: /Need you/ })
    expect(screen.getAllByRole('heading', { level: 2 }).map((h) => h.textContent)).toEqual([
      'Need you 1', 'Waiting for the transaction 1',
    ])
    expect(screen.getByText('No receipt could be read from the photo. Try a sharper one.')).toBeInTheDocument()
    expect(screen.queryByText(/Attached automatically/)).toBeNull()
    expect(screen.getByRole('tab', { name: /In the queue/ })).toHaveTextContent('2')
    await user.click(screen.getByRole('tab', { name: /Attached/ }))
    const link = screen.getByRole('link', { name: 'GIRASSOL' })
    expect(link).toHaveAttribute('href', '/transactions?open=tx-1')
    expect(link.parentElement).toHaveTextContent('Attached automatically to GIRASSOL · 3/10/2026 · Card')
    expect(screen.getByText('The items were saved with the purchase.')).toBeInTheDocument()
  })

  it('says so when a tab has nothing', async () => {
    serve([receipt({ status: 'linked', linked_by: 'auto', transaction: candidate() })])
    renderWithProviders(<ReceiptsPage />)
    expect(await screen.findByText('No receipts in the queue.')).toBeInTheDocument()
  })

  it('opens on the attached ones from their notification', async () => {
    serve([])
    renderWithProviders(<ReceiptsPage />, { route: '/receipts?tab=linked' })
    expect(await screen.findByText('No receipts attached lately.')).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: /Attached/ })).toHaveAttribute('aria-selected', 'true')
  })

  it('attaches the candidate that is picked', async () => {
    serve([receipt({
      status: 'review', reason: 'several',
      candidates: [candidate(), candidate({ transaction_id: 'tx-2', description: 'OTHER' })],
    })])
    const { user } = renderWithProviders(<ReceiptsPage />)
    expect(await screen.findByText('More than one transaction has this amount. Which one is it?')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Attach: OTHER' }))
    expect(client.post).toHaveBeenCalledWith('/receipt-queue/r-1/link', { transaction_id: 'tx-2' })
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith('Receipt attached'))
  })

  it('says when a candidate is one installment of the total', async () => {
    serve([receipt({ status: 'review', reason: 'unconfirmed', candidates: [candidate({ amount: '9.72', installments: 4 })] })])
    renderWithProviders(<ReceiptsPage />)
    expect(await screen.findByText(/^4 × R\$\s?9\.72$/)).toBeInTheDocument()
  })

  it('finds another transaction by name', async () => {
    serve([receipt()], [candidate({ transaction_id: 'tx-9', description: 'FOUND' })])
    const { user } = renderWithProviders(<ReceiptsPage />)
    await user.click(await screen.findByRole('button', { name: 'Choose transaction' }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText('Search transactions'), 'fou')
    await waitFor(() =>
      expect(client.get).toHaveBeenCalledWith('/receipt-queue/r-1/candidates', { params: { search: 'fou' } }))
    await user.click(within(dialog).getByRole('button', { name: 'Attach: FOUND' }))
    expect(client.post).toHaveBeenCalledWith('/receipt-queue/r-1/link', { transaction_id: 'tx-9' })
  })

  it('creates the transaction from what was read', async () => {
    serve([receipt({ status: 'review', reason: 'not_found' })])
    const { user } = renderWithProviders(<ReceiptsPage />)
    await user.click(await screen.findByRole('button', { name: 'Choose transaction' }))
    await user.click(await screen.findByRole('button', { name: 'Create transaction' }))
    const save = screen.getByRole('button', { name: 'Create transaction' })
    expect(screen.getByLabelText('Description')).toHaveValue('Girassol')
    expect(screen.getByLabelText('Amount')).toHaveValue('38.88')
    // No account is guessed.
    expect(save).toBeDisabled()
    await user.click(screen.getByLabelText('Account'))
    expect(screen.queryByRole('option', { name: 'Old' })).toBeNull()
    await user.click(await screen.findByRole('option', { name: 'Card' }))
    await user.click(save)
    expect(client.post).toHaveBeenCalledWith('/receipt-queue/r-1/transaction', {
      account_id: 'acc-1', description: 'Girassol', amount: '38.88', date: '2026-03-10', type: 'debit',
      currency: 'BRL', category_id: null,
    })
  })

  it('undoes a link and reads a failed one again', async () => {
    serve([
      receipt({ id: 'l', status: 'linked', linked_by: 'person', transaction: candidate() }),
      receipt({ id: 'f', status: 'failed', error_code: 'provider_error' }),
    ])
    const { user } = renderWithProviders(<ReceiptsPage />)
    await user.click(await screen.findByRole('tab', { name: /Attached/ }))
    await user.click(await screen.findByRole('button', { name: 'Undo' }))
    expect(client.post).toHaveBeenCalledWith('/receipt-queue/l/undo')
    await user.click(screen.getByRole('tab', { name: /In the queue/ }))
    await waitFor(() => expect(screen.getByRole('button', { name: 'Try again' })).toBeEnabled())
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(client.post).toHaveBeenCalledWith('/receipt-queue/f/retry')
  })

  it('shows the items that were read and saves a correction', async () => {
    serve([receipt()])
    client.put.mockResolvedValue({ data: receipt() })
    const { user } = renderWithProviders(<ReceiptsPage />)
    expect(await screen.findByText('ARROZ 5KG, LEITE 1L')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Items: 2' }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText('Matches the receipt total')).toBeInTheDocument()
    expect(within(dialog).getByRole('button', { name: 'Save' })).toBeDisabled()
    await user.click(within(dialog).getByRole('button', { name: /ARROZ 5KG/ }))
    const field = within(dialog).getByLabelText('Description')
    await user.clear(field)
    await user.type(field, 'Arroz')
    await user.click(within(dialog).getByRole('button', { name: 'Save' }))
    expect(client.put).toHaveBeenCalledWith('/receipt-queue/r-1/items', {
      ...ITEMS, items: [{ ...ITEMS.items[0], description: 'Arroz' }, ITEMS.items[1]],
    })
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  })

  it('asks before leaving a correction behind', async () => {
    serve([receipt()])
    const { user } = renderWithProviders(<ReceiptsPage />)
    await user.click(await screen.findByRole('button', { name: 'Items: 2' }))
    await user.click(await screen.findByRole('button', { name: /LEITE 1L/ }))
    await user.click(screen.getByRole('button', { name: 'Remove item' }))
    await user.keyboard('{Escape}')
    expect(await screen.findByRole('alertdialog')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Leave without saving' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(client.put).not.toHaveBeenCalled()
  })

  it('opens the items of the transaction once attached', async () => {
    serve([receipt({ status: 'linked', linked_by: 'auto', transaction: candidate() })])
    const { user } = renderWithProviders(<ReceiptsPage />)
    await user.click(await screen.findByRole('tab', { name: /Attached/ }))
    await user.click(await screen.findByRole('button', { name: 'Items' }))
    await screen.findByRole('dialog')
    await waitFor(() => expect(client.get).toHaveBeenCalledWith('/purchase-items/tx-1'))
  })

  it('asks before discarding', async () => {
    serve([receipt()])
    const { user } = renderWithProviders(<ReceiptsPage />)
    await user.click(await screen.findByRole('button', { name: 'Discard' }))
    expect(client.delete).not.toHaveBeenCalled()
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Discard' }))
    expect(client.delete).toHaveBeenCalledWith('/receipt-queue/r-1')
  })

  it('shows all the photos of a receipt', async () => {
    serve([receipt({ files: ['a.jpg', 'b.jpg'].map((name) => ({ name, content_type: 'image/jpeg', size: 1 })) })])
    const { user } = renderWithProviders(<ReceiptsPage />)
    await user.click(await screen.findByRole('button', { name: 'View: Girassol' }))
    expect(await screen.findByAltText('a.jpg')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Next' }))
    expect(await screen.findByAltText('b.jpg')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Next' })).toBeDisabled()
  })

  it('shows a receipt another app sent without photos', async () => {
    serve([receipt({ files: [], merchant: null })])
    renderWithProviders(<ReceiptsPage />)
    expect(await screen.findByRole('button', { name: 'Items: 2' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /^View/ })).toBeNull()
    expect(client.get.mock.calls.some(([url]) => url.includes('/files/'))).toBe(false)
  })

  it('gives a viewer nothing to change', async () => {
    workspace.canWrite = false
    serve([receipt({ status: 'review', reason: 'several', candidates: [candidate()] })])
    renderWithProviders(<ReceiptsPage />)
    await screen.findByText('Girassol')
    for (const name of [/Attach/, 'Discard', /Choose/]) expect(screen.queryByRole('button', { name })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Items: 2' }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText('ARROZ 5KG')).toBeInTheDocument()
    for (const name of ['Save', 'Add item']) expect(within(dialog).queryByRole('button', { name })).toBeNull()
  })

  it('says what is missing when no model reads documents', async () => {
    Object.assign(reader, { enabled: false, status: { enabled: false, vision: 'unknown' } })
    serve([])
    renderWithProviders(<ReceiptsPage />)
    expect(await screen.findByText(/Document reading is not set up/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Choose photos or PDFs' })).toBeNull()
  })
})

describe('items not saved yet', () => {
  const NOTICE = 'The items read are not saved yet. Check and save them.'
  const linked = (items_state: QueuedReceipt['items_state']) =>
    receipt({ status: 'linked', linked_by: 'person', transaction: candidate(), items_state })

  it('says so with a button, until they are saved', async () => {
    const purchase = { transaction_id: 'tx-1', saved: null, read: { status: 'done', attachment_ids: [], error_code: null }, proposal: ITEMS, note: null }
    let state: QueuedReceipt['items_state'] = 'proposed'
    client.get.mockImplementation(async (url: string) => {
      if (url === '/receipt-queue') return { data: { receipts: [linked(state)], max_photos: 10 } }
      if (url === '/purchase-items/tx-1') return { data: purchase }
      if (url.includes('/files/')) return { data: new Blob(['x']) }
      return { data: [] }
    })
    client.put.mockImplementation(async () => {
      state = 'saved'
      return { data: { ...purchase, saved: ITEMS, read: null, proposal: null } }
    })
    const { user } = renderWithProviders(<ReceiptsPage />)
    await user.click(await screen.findByRole('tab', { name: /Attached/ }))
    expect(screen.getByText(NOTICE)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Items' })).toBeNull()
    await user.click(screen.getByRole('button', { name: 'Check items' }))
    await user.click(await within(await screen.findByRole('dialog')).findByRole('button', { name: 'Save' }))
    expect(await screen.findByText('The items were saved with the purchase.')).toBeInTheDocument()
    expect(screen.queryByText(NOTICE)).toBeNull()
    expect(screen.getByRole('button', { name: 'Items' })).toBeInTheDocument()
  })

  it('leaves someone who only views the plain button', async () => {
    workspace.canWrite = false
    serve([linked('proposed')])
    const { user } = renderWithProviders(<ReceiptsPage />)
    await user.click(await screen.findByRole('tab', { name: /Attached/ }))
    expect(screen.getByText(NOTICE)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Check items' })).toBeNull()
    expect(screen.getByRole('button', { name: 'Items' })).toBeInTheDocument()
  })

  it('says it when a receipt is attached by hand', async () => {
    serve([receipt({ status: 'review', reason: 'unconfirmed', candidates: [candidate()] })])
    client.post.mockResolvedValue({ data: linked('proposed') })
    const { user } = renderWithProviders(<ReceiptsPage />)
    await user.click(await screen.findByRole('button', { name: /^Attach/ }))
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith(expect.any(String), { description: NOTICE }))
  })
})

describe('sending receipts', () => {
  const sent = () => client.post.mock.calls.map(([, form]) => (form as FormData).getAll('files').map((f) => (f as File).name))

  it('sends each photo as a receipt of its own', async () => {
    serve([])
    const { user } = renderWithProviders(<ReceiptsPage />)
    await user.upload(await screen.findByLabelText('Choose photos or PDFs', { selector: 'input' }), [photo('1.jpg'), photo('2.jpg')])
    await user.click(screen.getByRole('button', { name: 'Send (2)' }))
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith('Receipts sent: 2'))
    expect(sent()).toEqual([['1.jpg'], ['2.jpg']])
    expect(screen.queryByText('1.jpg')).toBeNull()
  })

  it('sends the photos of a long receipt together', async () => {
    serve([])
    const { user } = renderWithProviders(<ReceiptsPage />)
    await user.upload(await screen.findByLabelText('Choose photos or PDFs', { selector: 'input' }), [photo('1.jpg'), photo('2.jpg')])
    await user.click(screen.getByRole('radio', { name: 'All are photos of the same receipt' }))
    await user.click(screen.getByRole('button', { name: 'Send (1)' }))
    await waitFor(() => expect(sent()).toEqual([['1.jpg', '2.jpg']]))
  })

  it('keeps what was refused, with the reason', async () => {
    serve([])
    client.post.mockRejectedValueOnce(refusal('already_queued'))
    const { user } = renderWithProviders(<ReceiptsPage />)
    await user.upload(await screen.findByLabelText('Choose photos or PDFs', { selector: 'input' }), [photo('1.jpg'), photo('2.jpg')])
    await user.click(screen.getByRole('button', { name: 'Send (2)' }))
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('This receipt was already sent.', { description: '1.jpg' }))
    await waitFor(() => expect(screen.queryByText('2.jpg')).toBeNull())
    expect(screen.getByText('1.jpg')).toBeInTheDocument()
    client.post.mockRejectedValueOnce(refusal('', 413))
    await user.click(screen.getByRole('button', { name: 'Send (1)' }))
    await waitFor(() => expect(toast.error).toHaveBeenLastCalledWith('The file is too large.', { description: '1.jpg' }))
  })

  it('leaves out a file it cannot read', async () => {
    serve([])
    renderWithProviders(<ReceiptsPage />)
    const input = await screen.findByLabelText('Choose photos or PDFs', { selector: 'input' })
    fireEvent.change(input, { target: { files: [photo('a.heic', 'image/heic')] } })
    expect(toast.error).toHaveBeenCalledWith('Only PDF, PNG, JPEG and WebP files can be read.')
    expect(screen.queryByText('a.heic')).toBeNull()
  })
})
