import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'

import GoalsPage from '@/pages/goals'
import { goal as makeGoal } from '@/test/goal-fixtures'
import { renderWithProviders, t } from '@/test/utils'

// A net worth goal can sum only a Collection (ADR F0005).

const api = vi.hoisted(() => ({
  goals: { list: vi.fn(), create: vi.fn(), update: vi.fn(), delete: vi.fn() },
  accounts: { list: vi.fn() },
  assets: { list: vi.fn() },
  assetGroups: { list: vi.fn() },
  collections: { list: vi.fn() },
  currencies: { list: vi.fn() },
}))

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/lib/api', () => ({
  goals: api.goals,
  accounts: api.accounts,
  assets: api.assets,
  assetGroups: api.assetGroups,
  collections: api.collections,
  currencies: api.currencies,
}))
vi.mock('@/hooks/use-display-locale', () => ({ useDisplayLocale: () => 'en-US', useDateLocale: () => 'en-US', useDisplayLocaleSettled: () => true }))
vi.mock('@/contexts/auth-context', () => ({ useAuth: () => ({ user: { preferences: { currency_display: 'BRL' } } }) }))
vi.mock('@/contexts/workspace-context', () => ({ useWorkspace: () => ({ canWrite: true, current: { id: 'ws-1' } }) }))
vi.mock('@/hooks/use-privacy-mode', () => ({
  usePrivacyMode: () => ({ mask: (value: string) => value, privacyMode: false, MASK: '••••' }),
}))

const TODAY = '2026-12-14'

beforeEach(() => {
  vi.clearAllMocks()
  api.goals.list.mockResolvedValue([])
  api.goals.create.mockResolvedValue({})
  api.goals.update.mockResolvedValue({})
  api.accounts.list.mockResolvedValue([])
  api.assets.list.mockResolvedValue([])
  api.assetGroups.list.mockResolvedValue([])
  api.collections.list.mockResolvedValue([
    { id: 'col-mine', name: 'Mine', account_ids: [], wallet_ids: [] },
  ])
  api.currencies.list.mockResolvedValue([{ code: 'BRL', name: 'Real', flag: '🇧🇷' }])
})

afterEach(() => vi.restoreAllMocks())

it('does not say there are no goals while they load', async () => {
  let answer: (goals: unknown[]) => void = () => {}
  api.goals.list.mockReturnValue(new Promise((resolve) => { answer = resolve }))
  renderWithProviders(<GoalsPage />)
  expect(await screen.findByText(t('common.loading'))).toBeVisible()
  expect(screen.queryByText(t('goals.empty'))).not.toBeInTheDocument()
  answer([])
  expect(await screen.findByText(t('goals.empty'))).toBeVisible()
})

describe('GoalsPage net worth goals by collection', () => {
  async function openNewGoal() {
    const rendered = renderWithProviders(<GoalsPage />)
    await rendered.user.click(await screen.findByRole('button', { name: t('goals.add') }))
    await rendered.user.type(screen.getByLabelText(t('goals.name')), 'First million')
    await rendered.user.type(screen.getByLabelText(t('goals.targetAmount')), '1000000')
    return rendered
  }

  it('saves the chosen collection on a net worth goal', async () => {
    const { user } = await openNewGoal()
    await user.selectOptions(screen.getByLabelText(t('goals.trackingType')), 'net_worth_gross')
    await user.selectOptions(await screen.findByLabelText(t('goals.collection')), 'col-mine')

    await user.click(screen.getByRole('button', { name: t('common.save') }))

    await waitFor(() => expect(api.goals.create).toHaveBeenCalledTimes(1))
    const payload = api.goals.create.mock.calls[0][0] as Record<string, unknown>
    expect(payload.tracking_type).toBe('net_worth_gross')
    expect(payload.collection_id).toBe('col-mine')
  })

  it('sums the whole workspace when no collection is chosen', async () => {
    const { user } = await openNewGoal()
    await user.selectOptions(screen.getByLabelText(t('goals.trackingType')), 'net_worth')
    // Optional: the empty choice is the whole workspace, not a prompt to fill.
    const select = await screen.findByLabelText(t('goals.collection'))
    expect(select).not.toBeRequired()
    expect(select).toHaveDisplayValue(t('goals.wholeWorkspace'))

    await user.click(screen.getByRole('button', { name: t('common.save') }))

    await waitFor(() => expect(api.goals.create).toHaveBeenCalledTimes(1))
    const payload = api.goals.create.mock.calls[0][0] as Record<string, unknown>
    expect(payload.collection_id).toBeNull()
  })

  it('offers the collection only for net worth goals', async () => {
    const { user } = await openNewGoal()
    await user.selectOptions(screen.getByLabelText(t('goals.trackingType')), 'manual')
    expect(screen.queryByLabelText(t('goals.collection'))).not.toBeInTheDocument()
  })

  it('names the collection on the goal card', async () => {
    api.goals.list.mockResolvedValue([
      makeGoal({
        id: 'g1', name: 'Her net worth', currency: 'BRL', tracking_type: 'net_worth',
        collection_id: 'col-mine', collection_name: 'Mine',
      }, TODAY),
    ])
    renderWithProviders(<GoalsPage />)

    expect(await screen.findByText('Her net worth')).toBeInTheDocument()
    expect(screen.getByText('Mine')).toBeInTheDocument()
  })
})
