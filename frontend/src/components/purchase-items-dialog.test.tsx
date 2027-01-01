import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, screen, waitFor, within } from '@testing-library/react'

import { MobileTransactionRow } from '@/components/mobile-transaction-row'
import { PurchaseItemsButton, PurchaseItemsDialog } from '@/components/purchase-items-dialog'
import type { PurchaseItems } from '@/lib/purchase-items'
import { renderWithProviders, t } from '@/test/utils'
import type { Transaction } from '@/types'

const { client, files, workspace, ai } = vi.hoisted(() => ({
  client: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() },
  files: { list: vi.fn(), upload: vi.fn(), downloadUrl: vi.fn(), delete: vi.fn() },
  workspace: { canWrite: true },
  ai: { enabled: true },
}))

vi.mock('@/lib/api', () => ({
  default: client,
  transactions: { attachments: files },
  settings: { attachments: () => Promise.resolve({ allowed_extensions: [], max_file_size_mb: 10, max_attachments_per_transaction: 3 }) },
}))
vi.mock('@/hooks/use-display-locale', () => ({
  useDisplayLocale: () => 'en-US',
  useDateLocale: () => 'en-US',
  useDisplayLocaleSettled: () => true,
  useDisplayLocaleFailed: () => false,
}))
vi.mock('@/hooks/use-document-extraction', async (original) => ({
  ...(await original<object>()),
  useDocumentAiStatus: () => ({ enabled: ai.enabled }),
}))
vi.mock('@/contexts/workspace-context', async () => {
  const { createContext } = await import('react')
  return { useWorkspace: () => workspace, WorkspaceContext: createContext(null) }
})

const TX = {
  id: 'tx-1', description: 'MERCADO', payee: 'Mercado', amount: -37.88, currency: 'USD', date: '2026-12-11',
  type: 'debit', status: 'posted',
} as unknown as Transaction
const CONTENT = {
  items: [
    { description: 'RICE 5KG', quantity: '1.000', unit: 'UN', unit_price: '27.9000', amount: '27.90' },
    { description: 'GARLIC', quantity: '0.250', unit: 'KG', unit_price: '39.9000', amount: '9.98' },
  ],
  currency: 'USD', total: '37.88', discount: '0', extra: '0',
}
const EMPTY: PurchaseItems = { transaction_id: 'tx-1', saved: null, read: null, proposal: null }
const photo = (id: string) => ({ id, filename: `${id}.jpg`, content_type: 'image/jpeg', size: 1 })

let server: PurchaseItems
const open = (onClose = vi.fn()) => ({ onClose, ...renderWithProviders(<PurchaseItemsDialog transaction={TX} onClose={onClose} />) })
const button = (key: string) => screen.findByRole('button', { name: t(key) })

beforeEach(() => {
  vi.clearAllMocks()
  workspace.canWrite = true
  ai.enabled = true
  server = EMPTY
  client.get.mockImplementation(() => Promise.resolve({ data: server }))
  client.put.mockImplementation((_url: string, saved: PurchaseItems['saved']) => Promise.resolve({ data: { ...EMPTY, saved } }))
  client.delete.mockImplementation(() => { server = EMPTY; return Promise.resolve({}) })
  files.list.mockResolvedValue([])
  files.downloadUrl.mockResolvedValue('blob:x')
  URL.revokeObjectURL = vi.fn()
})

describe('PurchaseItemsDialog', () => {
  it('lists what was kept and says it adds up', async () => {
    server = { ...EMPTY, saved: CONTENT }
    open()
    const garlic = await screen.findByRole('button', { name: /GARLIC/ })
    expect(garlic).toHaveTextContent('0.25 KG × $39.90')
    expect(garlic).toHaveTextContent('$9.98')
    expect(within(garlic).getByTestId('edit-mark')).toBeInTheDocument()
    expect(screen.getByText(t('purchaseItems.matches'))).toBeInTheDocument()
    expect(await button('common.save')).toBeDisabled()
  })

  it('deletes a photo after asking, and keeps the items', async () => {
    server = { ...EMPTY, saved: CONTENT }
    files.list.mockResolvedValue([photo('a'), photo('b')])
    files.delete.mockImplementation(() => { files.list.mockResolvedValue([photo('b')]); return Promise.resolve() })
    const { user } = open()
    await user.click(await screen.findByRole('button', { name: t('purchaseItems.openPhoto', { name: 'a.jpg' }) }))
    await user.click(await button('common.delete'))
    expect(files.delete).not.toHaveBeenCalled()
    expect(screen.getByText(t('transactions.attachmentDeleteConfirm'))).toBeInTheDocument()
    await user.click(await button('common.delete'))
    await waitFor(() => expect(files.delete).toHaveBeenCalledWith('tx-1', 'a'))
    await waitFor(() => expect(screen.queryByRole('button', { name: t('purchaseItems.openPhoto', { name: 'a.jpg' }) })).not.toBeInTheDocument())
    expect(await screen.findByRole('button', { name: /GARLIC/ })).toBeInTheDocument()
    expect(client.put).not.toHaveBeenCalled()
  })

  it('does not offer to delete a photo to someone who only views', async () => {
    workspace.canWrite = false
    files.list.mockResolvedValue([photo('a')])
    const { user } = open()
    await user.click(await screen.findByRole('button', { name: t('purchaseItems.openPhoto', { name: 'a.jpg' }) }))
    expect(await screen.findByText('a.jpg')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: t('common.delete') })).not.toBeInTheDocument()
  })

  it('edits a line, shows the difference and saves', async () => {
    server = { ...EMPTY, saved: CONTENT }
    const { user, onClose } = open()
    await user.click(await screen.findByRole('button', { name: /GARLIC/ }))
    const quantity = screen.getByLabelText(t('purchaseItems.quantity'))
    await user.clear(quantity)
    await user.type(quantity, '0.5')
    expect(screen.getByLabelText(t('purchaseItems.amount'))).toHaveValue('19.95')
    expect(screen.getByText(t('purchaseItems.over', { amount: '$9.97' }))).toBeInTheDocument()
    await user.click(await button('common.save'))
    await waitFor(() => expect(onClose).toHaveBeenCalled())
    const [url, sent] = client.put.mock.calls[0]
    expect(url).toBe('/purchase-items/tx-1')
    expect(sent.items[1]).toEqual({ description: 'GARLIC', quantity: '0.500', unit: 'KG', unit_price: '39.9000', amount: '19.95' })
  })

  it('does not save a line without a name', async () => {
    const { user } = open()
    await user.click(await button('purchaseItems.addItem'))
    await user.type(screen.getByLabelText(t('purchaseItems.amount')), '3')
    expect(screen.getByText(t('purchaseItems.needsDescription'))).toBeInTheDocument()
    expect(await button('common.save')).toBeDisabled()
    await user.type(screen.getByLabelText(t('purchaseItems.description')), 'Milk')
    expect(await button('common.save')).toBeEnabled()
  })

  it('asks before losing changes', async () => {
    const { user, onClose } = open()
    await user.click(await button('purchaseItems.addItem'))
    await user.type(screen.getByLabelText(t('purchaseItems.description')), 'Milk')
    await user.keyboard('{Escape}')
    expect(onClose).not.toHaveBeenCalled()
    await user.click(await button('purchaseItems.keepEditing'))
    expect(screen.getByLabelText(t('purchaseItems.description'))).toHaveValue('Milk')
    await user.keyboard('{Escape}')
    await user.click(await button('purchaseItems.leave'))
    expect(onClose).toHaveBeenCalled()
  })

  it('reads the photos in the order chosen, then offers what was read', async () => {
    files.list.mockResolvedValue([photo('a'), photo('b'), photo('c')])
    client.post.mockImplementation(() => {
      server = { ...EMPTY, read: { status: 'done', attachment_ids: ['b', 'a'], error_code: null }, proposal: CONTENT }
      return Promise.resolve({ data: { ...EMPTY, read: { status: 'pending', attachment_ids: ['b', 'a'], error_code: null } } })
    })
    const { user } = open()
    await user.click(await screen.findByRole('checkbox', { name: t('purchaseItems.includePhoto', { name: 'c.jpg' }) }))
    await user.click(screen.getAllByRole('button', { name: t('purchaseItems.moveLater') })[0])
    await user.click(await button('purchaseItems.read'))
    expect(client.post).toHaveBeenCalledWith('/purchase-items/tx-1/read', { attachment_ids: ['b', 'a'] })
    expect(await screen.findByText(t('purchaseItems.readingHint'))).toBeInTheDocument()
    expect(await button('purchaseItems.addItem')).toBeDisabled()

    expect(await screen.findByText(t('purchaseItems.proposal'), {}, { timeout: 4000 })).toBeInTheDocument()
    expect(await button('common.save')).toBeEnabled()
    await user.click(await button('purchaseItems.discard'))
    await waitFor(() => expect(screen.queryByText(/GARLIC/)).not.toBeInTheDocument())
  })

  it('says why a read failed', async () => {
    server = { ...EMPTY, read: { status: 'failed', attachment_ids: [], error_code: 'no_items' } }
    open()
    expect(await screen.findByText(t('purchaseItems.errors.no_items'))).toBeInTheDocument()
  })

  it('attaches photos one after the other, up to the limit', async () => {
    files.list.mockResolvedValue([photo('a')])
    files.upload.mockImplementation((_id: string, file: File) => Promise.resolve(photo(file.name)))
    open()
    const input = await screen.findByLabelText(t('purchaseItems.addPhotos'), { selector: 'input' })
    await screen.findByRole('checkbox', { name: t('purchaseItems.includePhoto', { name: 'a.jpg' }) })
    const jpeg = (name: string) => new File(['x'], name, { type: 'image/jpeg' })
    fireEvent.change(input, { target: { files: [jpeg('1'), new File(['x'], 'n.txt', { type: 'text/plain' }), jpeg('2'), jpeg('3')] } })
    await waitFor(() => expect(files.upload).toHaveBeenCalledTimes(2))
    expect(files.upload.mock.calls.map(([, file]) => file.name)).toEqual(['1', '2'])
  })

  it('without document reading, items are typed in', async () => {
    ai.enabled = false
    open()
    expect(await screen.findByText(t('purchaseItems.emptyByHand'))).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: t('purchaseItems.read') })).not.toBeInTheDocument()
  })

  it('a viewer only looks', async () => {
    workspace.canWrite = false
    server = { ...EMPTY, saved: CONTENT }
    open()
    expect(await screen.findByRole('button', { name: /GARLIC/ })).toBeDisabled()
    expect(screen.queryByTestId('edit-mark')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: t('common.save') })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: t('purchaseItems.addItem') })).not.toBeInTheDocument()
  })
})

describe('the ways in', () => {
  it('the button inside a transaction opens the screen without submitting its form', async () => {
    const submit = vi.fn((event: React.FormEvent) => event.preventDefault())
    const { user } = renderWithProviders(<form onSubmit={submit}><PurchaseItemsButton transaction={TX} /></form>)
    await user.click(await button('purchaseItems.title'))
    const dialog = await screen.findByRole('dialog')
    await user.click(await within(dialog).findByRole('button', { name: t('purchaseItems.addItem') }))
    await user.type(screen.getByLabelText(t('purchaseItems.description')), 'Milk{Enter}')
    await user.click(await button('common.save'))
    await waitFor(() => expect(client.put).toHaveBeenCalled())
    expect(submit).not.toHaveBeenCalled()
  })

  it('the button hands on the note that saving left on the transaction', async () => {
    const onNote = vi.fn()
    client.put.mockResolvedValueOnce({ data: { ...EMPTY, saved: CONTENT, note: 'Garlic (written by AI)' } })
    const { user } = renderWithProviders(<PurchaseItemsButton transaction={TX} onNote={onNote} />)
    await user.click(await button('purchaseItems.title'))
    const dialog = await screen.findByRole('dialog')
    await user.click(await within(dialog).findByRole('button', { name: t('purchaseItems.addItem') }))
    await user.type(screen.getByLabelText(t('purchaseItems.description')), 'Garlic')
    await user.click(await button('common.save'))
    await waitFor(() => expect(onNote).toHaveBeenCalledWith('Garlic (written by AI)'))
  })

  it('the mark on a phone row opens the items, not the transaction', async () => {
    const onClick = vi.fn()
    const onOpenItems = vi.fn()
    const { user } = renderWithProviders(
      <MobileTransactionRow
        tx={TX} account={undefined} groupName={undefined} selected={false} selectable={false} canWrite highlighted={false}
        locale="en-US" userCurrency="USD" onSelect={vi.fn()} onClick={onClick} onOpenItems={onOpenItems}
      />,
    )
    await user.click(await button('purchaseItems.title'))
    expect(onOpenItems).toHaveBeenCalledWith(TX)
    expect(onClick).not.toHaveBeenCalled()
  })
})
