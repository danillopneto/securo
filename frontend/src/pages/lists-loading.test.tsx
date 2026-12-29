import { createContext } from 'react'
import { beforeEach, expect, it, vi } from 'vitest'
import { screen } from '@testing-library/react'

import { ImportHistory } from '@/components/import-history'
import RecurringPage from '@/pages/recurring'
import RulesPage from '@/pages/rules'
import { renderWithProviders, t } from '@/test/utils'

// A list still on its way is not an empty one.

const { lists, never } = vi.hoisted(() => {
  const never = () => new Promise(() => {})
  return { never, lists: { rules: vi.fn(), recurring: vi.fn(), logs: vi.fn() } }
})
vi.mock('@/lib/api', () => ({
  rules: { list: lists.rules, packs: never },
  recurring: { list: lists.recurring, recentPriceChanges: async () => [], monthSummary: never },
  importLogs: { list: lists.logs },
  categories: { list: async () => [], listIncludingHidden: async () => [] },
  categoryGroups: { list: async () => [], listIncludingHidden: async () => [] },
  accounts: { list: async () => [] },
  payees: { list: async () => [] },
  currencies: { list: async () => [] },
  reconciliation: { suggestions: async () => [], rules: async () => [] },
}))
vi.mock('@/contexts/auth-context', () => ({ useAuth: () => ({ user: { preferences: { currency_display: 'USD' } } }) }))
vi.mock('@/contexts/workspace-context', () => ({
  useWorkspace: () => ({ canWrite: true, hasModule: () => true }),
  useHasModule: () => () => true,
  WorkspaceContext: createContext<{ canWrite: boolean } | undefined>({ canWrite: true }),
}))
vi.mock('@/contexts/collection-filter-context', () => ({
  useCollectionFilter: () => ({ activeAccountIds: null, activeWalletIds: null }),
}))

beforeEach(() => vi.clearAllMocks())

it.each([
  ['rules', RulesPage, lists.rules, 'rules.empty'],
  ['recurring', RecurringPage, lists.recurring, 'recurring.empty'],
  ['imports', ImportHistory, lists.logs, 'import.noHistory'],
] as const)('%s: says it is loading, then that there is nothing', async (_, Page, list, empty) => {
  let answer: (rows: unknown[]) => void = () => {}
  list.mockReturnValue(new Promise((resolve) => { answer = resolve }))
  const View = Page as React.ComponentType
  renderWithProviders(<View />)
  expect((await screen.findAllByText(t('common.loading'))).length).toBeGreaterThan(0)
  expect(screen.queryByText(t(empty))).not.toBeInTheDocument()
  answer([])
  expect(await screen.findByText(t(empty))).toBeVisible()
})
