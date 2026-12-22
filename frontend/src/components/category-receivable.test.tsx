import { beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'

import { CategoryReceivableBadge, CategoryReceivableButton } from '@/components/category-receivable'
import { renderWithProviders, t } from '@/test/utils'
import type { Category } from '@/types'

const { client, workspace, payees, members } = vi.hoisted(() => ({
  client: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() },
  workspace: { canWrite: true, current: { id: 'ws' }, hasModule: (() => true) as (id: string) => boolean },
  payees: { list: vi.fn() },
  members: { listMembers: vi.fn() },
}))

vi.mock('@/lib/api', () => ({ default: client, payees, workspaces: members }))
vi.mock('@/contexts/workspace-context', async () => {
  const { createContext } = await import('react')
  return { useWorkspace: () => workspace, WorkspaceContext: createContext(null) }
})

const PAPAI = { id: 'cat-papai', name: 'Papai (Nelson)' } as Category

beforeEach(() => {
  vi.clearAllMocks()
  workspace.hasModule = () => true
  client.get.mockResolvedValue({ data: [] })
  client.put.mockResolvedValue({ data: {} })
  payees.list.mockResolvedValue([{ id: 'p-pai', name: 'Pai' }, { id: 'p-mae', name: 'Mãe' }])
  members.listMembers.mockResolvedValue([
    { user_id: 'u-dani', email: 'dani@example.com', display_name: 'Danillo' },
    { user_id: 'u-day', email: 'dayanne@example.com', display_name: null },
  ])
})

function owed(over: object = {}) {
  client.get.mockResolvedValue({
    data: [{ category_id: 'cat-papai', payee_id: 'p-pai', next_month: false, due_day: null, is_active: true, ...over }],
  })
}

describe('CategoryReceivableButton', () => {
  it('sets a category up to be owed back the month after, on a fixed day', async () => {
    const user = userEvent.setup()
    renderWithProviders(<CategoryReceivableButton category={PAPAI} />)
    const button = screen.getByRole('button', { name: t('bills.receivable.actionFor', { name: 'Papai (Nelson)' }) })
    expect(button).toHaveAttribute('aria-pressed', 'false')
    await user.click(button)
    expect(screen.getByText(t('bills.receivable.help'))).toBeInTheDocument()
    // No payee yet: nothing to save.
    expect(screen.getByRole('button', { name: t('common.save') })).toBeDisabled()

    await user.click(screen.getByRole('button', { name: new RegExp(t('bills.receivable.payee')) }))
    await user.click(await screen.findByRole('option', { name: 'Pai' }))
    await user.click(screen.getByRole('combobox', { name: t('bills.receivable.responsible') }))
    await user.click(await screen.findByRole('option', { name: 'dayanne' }))
    expect(screen.getByText(t('bills.receivable.sameMonthHint'))).toBeInTheDocument()
    await user.click(screen.getByRole('combobox', { name: t('bills.receivable.charge') }))
    await user.click(await screen.findByRole('option', { name: t('bills.receivable.nextMonth') }))
    expect(screen.getByText(t('bills.receivable.nextMonthHint'))).toBeInTheDocument()
    await user.click(screen.getByRole('combobox', { name: t('bills.receivable.due') }))
    await user.click(await screen.findByRole('option', { name: t('bills.receivable.dueDay') }))
    const day = screen.getByLabelText(t('bills.receivable.day'))
    await user.clear(day)
    await user.type(day, '40')
    expect(screen.getByText(t('bills.receivable.dayInvalid'))).toBeInTheDocument()
    await user.clear(day)
    await user.type(day, '31')
    await user.click(screen.getByRole('button', { name: t('common.save') }))
    await waitFor(() => expect(client.put).toHaveBeenCalledWith('/bills/category-receivables/cat-papai', {
      payee_id: 'p-pai', responsible_user_id: 'u-day', next_month: true, due_day: 31, is_active: true,
    }))
  })

  it('turns one off without losing what it was set to', async () => {
    owed({ next_month: true, responsible_user_id: 'u-day' })
    const user = userEvent.setup()
    renderWithProviders(<CategoryReceivableButton category={PAPAI} />)
    const button = screen.getByRole('button', { name: t('bills.receivable.actionFor', { name: 'Papai (Nelson)' }) })
    await waitFor(() => expect(button).toHaveAttribute('aria-pressed', 'true'))
    await user.click(button)
    await user.click(screen.getByRole('checkbox', { name: t('bills.receivable.enabled') }))
    await user.click(screen.getByRole('button', { name: t('common.save') }))
    await waitFor(() => expect(client.put).toHaveBeenCalledWith('/bills/category-receivables/cat-papai', {
      payee_id: 'p-pai', responsible_user_id: 'u-day', next_month: true, due_day: null, is_active: false,
    }))
  })

  it('is not offered without the payees or the bills', () => {
    workspace.hasModule = (id: string) => id !== 'payees'
    renderWithProviders(<CategoryReceivableButton category={PAPAI} />)
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })
})

describe('CategoryReceivableBadge', () => {
  it('says who owes the category back', async () => {
    owed()
    renderWithProviders(<CategoryReceivableBadge category={PAPAI} />)
    expect(await screen.findByText(t('bills.receivable.badge', { name: 'Pai' }))).toBeInTheDocument()
  })

  it('says nothing while it is off', async () => {
    owed({ is_active: false })
    renderWithProviders(<CategoryReceivableBadge category={PAPAI} />)
    await waitFor(() => expect(client.get).toHaveBeenCalled())
    expect(screen.queryByText(t('bills.receivable.badge', { name: 'Pai' }))).not.toBeInTheDocument()
  })
})
