// The supermarkets' side of "Compare prices" and the shopping list (ADR F0072).
import { beforeEach, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'

import type { MarketPrice } from '@/lib/supermarket-prices'
import PriceComparePage from '@/pages/price-compare'
import ShoppingListPage from '@/pages/shopping-list'
import { renderWithProviders } from '@/test/utils'

const { client, reader, workspace, auth } = vi.hoisted(() => ({
  client: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() },
  reader: { available: true, enabled: true, status: { enabled: true, vision: 'yes' } as object | undefined, isLoading: false },
  workspace: { canWrite: true, hasModule: () => true },
  auth: { user: { is_superuser: false } },
}))
vi.mock('@/lib/api', () => ({ default: client }))
vi.mock('@/hooks/use-document-extraction', async (original) => ({
  ...(await original<typeof import('@/hooks/use-document-extraction')>()), useDocumentAiStatus: () => reader,
}))
vi.mock('@/hooks/use-feature-flags', () => ({ useFeatureFlags: () => ({ isLoading: false, supermarketPricesEnabled: true }) }))
vi.mock('@/hooks/use-display-locale', () => ({ useDisplayLocale: () => 'en-US', useDateLocale: () => 'en-US' }))
vi.mock('@/hooks/use-privacy-mode', () => ({ usePrivacyMode: () => ({ privacyMode: false, mask: (value: string) => value }) }))
vi.mock('@/contexts/workspace-context', () => ({ useWorkspace: () => workspace }))
vi.mock('@/contexts/auth-context', () => ({ useAuth: () => auth }))

const price = (market: string, amount: string, over: Partial<MarketPrice> = {}): MarketPrice => ({
  market, market_name: market === 'costa' ? 'Costa' : 'Cerrado', name: 'CAFE 500G', price: amount, normal_price: null, currency: 'BRL',
  unit: 'UN', per_measure: null, measure: null, club: false, current: true, valid_until: '2099-01-20', last_seen_on: '2027-01-10',
  flyer_url: null, ...over,
})
const COFFEE = {
  id: 'p1', name: 'Café Rancheiro 500g',
  prices: [price('costa', '23.99', { flyer_url: 'https://costa.example/f.jpg' }), price('cerrado', '27.90', { current: false, last_seen_on: '2026-12-30' })],
}
const OIL = { id: 'p2', name: 'Óleo 900ml', prices: [price('cerrado', '7.69')] }
const MARKETS = [['cerrado', 'Cerrado'], ['costa', 'Costa']].map(([key, name]) => ({
  key, name, city: 'X', prices_since: '2026-07-01', last_collected_on: '2027-01-10', collected_today: true, flyers_not_read_yet: 0, still_collected: true,
}))
let hasKey = true
let list: unknown[] = []

beforeEach(() => {
  vi.clearAllMocks()
  Object.assign(reader, { available: true, enabled: true, status: { enabled: true, vision: 'yes' } })
  workspace.canWrite = true
  auth.user.is_superuser = false
  hasKey = true
  list = [COFFEE, OIL]
  client.put.mockResolvedValue({})
  client.delete.mockResolvedValue({})
  client.get.mockImplementation(async (url: string) => {
    if (url === '/price-checks') return { data: [] }
    if (url === '/price-checks/key') return { data: { has_key: hasKey, invalid: false, can_store_secrets: true } }
    if (url === '/price-checks/key/usage') return { data: { searches_left: 200, error_code: null } }
    if (url === '/supermarket-prices') return { data: { markets: MARKETS, ending_today: [OIL], ending_total: 1 } }
    if (url === '/supermarket-prices/search') return { data: { products: [COFFEE], total: 1 } }
    if (url === '/supermarket-prices/similar') return { data: [{ ...COFFEE, exact: true }, { ...OIL, exact: false }] }
    if (url === '/supermarket-prices/list') return { data: list }
    if (url === '/supermarket-prices/list/suggestions') return { data: [] }
    if (url === '/supermarket-prices/products/p1') {
      return { data: {
        ...COFFEE, listed: false, paid: [{ date: '2027-01-02', price: '26.00', currency: 'BRL', description: 'CAFE RANCH', shop: 'Mercado X' }],
        periods: [{ market: 'costa', market_name: 'Costa', unit: 'UN', price: '23.99', club: false, first_seen_on: '2027-01-08', last_seen_on: '2027-01-10', flyer_url: 'https://costa.example/f.jpg' }],
      } }
    }
    throw new Error(`unexpected ${url}`)
  })
})
const open = (route = '/price-compare') => renderWithProviders(<PriceComparePage />, { route })

it('works with no reader, no key and no right to write', async () => {
  Object.assign(reader, { available: false, enabled: false, status: undefined })
  workspace.canWrite = false
  const { user } = open()
  expect(await screen.findByRole('heading', { name: 'Offers that end today' })).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Choose a photo' })).not.toBeInTheDocument()
  expect(screen.queryByRole('checkbox')).not.toBeInTheDocument()
  await user.type(screen.getByLabelText('Product'), 'cafe')
  await user.click(await screen.findByRole('button', { name: /Café Rancheiro/ }))
  expect(await screen.findByRole('heading', { name: 'Costa: R$23.99' })).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Add to my list' })).not.toBeInTheDocument()
  // Back to what was typed.
  await user.click(screen.getByRole('button', { name: 'Back' }))
  expect(await screen.findByLabelText('Product')).toHaveValue('cafe')
})

it('takes a photo without a key, and offers to add one', async () => {
  hasKey = false
  const { user } = open()
  expect(await screen.findByRole('button', { name: 'Choose a photo' })).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'Add a key to search the internet' }))
  expect(screen.getByLabelText('Your key')).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'Back' }))
  expect(await screen.findByRole('button', { name: 'Choose a photo' })).toBeInTheDocument()
})

it('goes to the internet only when asked', async () => {
  const { user } = open()
  await user.type(await screen.findByLabelText('Or type the product'), 'cafe')
  expect(screen.queryByRole('button', { name: 'Continue' })).not.toBeInTheDocument()
  await user.click(screen.getByRole('checkbox', { name: 'Internet' }))
  await user.click(screen.getByRole('button', { name: 'Continue' }))
  expect(screen.getByText('Uses one of your searches this month.')).toBeInTheDocument()
  // Without the internet, the product confirmed is looked for nearby and spends nothing.
  await user.click(screen.getByRole('checkbox', { name: 'Internet' }))
  await user.type(screen.getByLabelText('Price in this shop'), '27.90')
  await user.click(screen.getByRole('button', { name: 'Cerrado' }))
  await user.click(screen.getByRole('button', { name: 'Compare prices' }))
  expect(await screen.findByText('R$3.91 cheaper at Costa')).toBeInTheDocument()
  expect(screen.getByText(/^Costa · Offer until/)).toBeInTheDocument()
  expect(client.post).not.toHaveBeenCalled()
})

it('shows each supermarket, its flyer and the days of old prices, and lists the product', async () => {
  const { user } = open('/price-compare?product=p1')
  const offers = await screen.findByRole('region', { name: 'Nearby supermarkets' })
  expect(within(offers).getByRole('link', { name: 'See the flyer' })).toHaveAttribute('rel', 'noopener noreferrer')
  expect(within(offers).getByText('Last price seen, 12/30/26')).toBeInTheDocument()
  const history = screen.getByRole('region', { name: 'Price history' })
  expect(within(history).getByRole('button', { name: '3M' })).toHaveAttribute('aria-pressed', 'true')
  expect(screen.getByText('Mercado X')).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'Add to my list' }))
  expect(client.put).toHaveBeenCalledWith('/supermarket-prices/list/p1')
})

it('shows the page of pending answers only to an administrator', async () => {
  const first = open()
  await screen.findByRole('link', { name: 'My list' })
  expect(screen.queryByRole('link', { name: 'Supermarket prices' })).not.toBeInTheDocument()
  first.unmount()
  auth.user.is_superuser = true
  open()
  expect(await screen.findByRole('link', { name: 'Supermarket prices' })).toHaveAttribute('href', '/admin/supermarket-prices')
})

it('splits the list by supermarket, adds and removes', async () => {
  const { user } = renderWithProviders(<ShoppingListPage />)
  expect(await screen.findByText('R$31.68')).toBeInTheDocument()
  expect(screen.getByRole('region', { name: 'Costa' })).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'One supermarket' }))
  expect(screen.getAllByText(/No offer today: /)).toHaveLength(2)
  await user.click(screen.getAllByRole('button', { name: 'Remove from the list: Óleo 900ml' })[0])
  await waitFor(() => expect(client.delete).toHaveBeenCalledWith('/supermarket-prices/list/p2'))
})

it('lets who only reads see the list, and says when it is empty', async () => {
  workspace.canWrite = false
  list = []
  renderWithProviders(<ShoppingListPage />)
  expect(await screen.findByText(/Your list is empty/)).toBeInTheDocument()
  expect(screen.queryByLabelText('Add a product')).not.toBeInTheDocument()
})
