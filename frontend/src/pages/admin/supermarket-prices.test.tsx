import { beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Link, Route, Routes } from 'react-router-dom'

import { supermarketAdminApi, type SupermarketAdminState } from '@/lib/supermarket-admin'
import { renderWithProviders } from '@/test/utils'

import SupermarketPricesAdminPage from './supermarket-prices'

const flags = vi.hoisted(() => ({ supermarketPricesEnabled: true, managedInstance: false, isKnown: true }))

vi.mock('@/hooks/use-feature-flags', () => ({ useFeatureFlags: () => flags }))
vi.mock('@/hooks/use-display-locale', () => ({ useDisplayLocale: () => 'en-US', useDateLocale: () => 'en-US' }))
vi.mock('@/lib/supermarket-admin', async (original) => ({
  ...(await original<typeof import('@/lib/supermarket-admin')>()),
  supermarketAdminApi: { get: vi.fn(), save: vi.fn(), answerPair: vi.fn(), answerOffer: vi.fn(), undo: vi.fn() },
}))

const market = {
  key: 'cerrado', name: 'Cerrado', city: 'Goiânia', on: true, can_read: true, day: '2027-01-01', today: true,
  status: 'ok' as const, error_code: null, finished_at: '2027-01-01T09:12:00Z', offers: 188,
  flyers_read: null, flyers_waiting: 0, flyers_failed: 0,
}
const state: SupermarketAdminState = {
  collect: true,
  markets: [market, {
    ...market, key: 'costa', name: 'Costa', status: 'failed', error_code: 'ocr_down', flyers_read: 12, flyers_waiting: 3,
  }],
  suggester: {
    available: true, connection_id: null, others_name: null, error_code: null,
    choices: [{ id: 'c1', name: 'Gemini', model: 'flash' }],
  },
  pairs: [{
    id: 'p1', one: { name: 'Arroz Cristal 5kg', supermarkets: ['Costa'] },
    other: { name: 'Arroz Tipo 1 Cristal 5kg', supermarkets: ['Tatico'] }, suggestion: 'same',
  }],
  offers: [{
    id: 'o1', supermarket: 'Tatico', name: 'Picanha', price: '49.90', other_price: '43.90', currency: 'BRL',
    unit: 'KG', valid_until: '2027-01-03', flyer_url: 'https://example.com/flyer.jpg',
  }],
  answered: [{
    id: 'p2', kind: 'pair', answer: 'same', by_rule: true, answered_at: '2027-01-01T09:12:00Z',
    one: 'Leite Integral 1L', other: 'Leite Integral 1 L', price: null, currency: null,
  }],
}

beforeEach(() => {
  vi.clearAllMocks()
  Object.assign(flags, { supermarketPricesEnabled: true, managedInstance: false, isKnown: true })
  vi.mocked(supermarketAdminApi.get).mockResolvedValue(state)
  vi.mocked(supermarketAdminApi.save).mockResolvedValue(state)
})

describe('SupermarketPricesAdminPage', () => {
  const pages = (
    <Routes>
      <Route path="/admin" element={<p>Admin page</p>} />
      <Route path="/price-compare" element={<Link to="/prices">Open</Link>} />
      <Route path="/prices" element={<SupermarketPricesAdminPage />} />
    </Routes>
  )

  it('goes back to the page it was opened from', async () => {
    renderWithProviders(pages, { route: '/price-compare' })
    await userEvent.click(screen.getByRole('link', { name: 'Open' }))
    await userEvent.click(await screen.findByRole('button', { name: 'Back' }))
    expect(await screen.findByRole('link', { name: 'Open' })).toBeInTheDocument()
  })

  it('goes back to the admin page when opened by its address', async () => {
    renderWithProviders(pages, { route: '/prices' })
    await userEvent.click(screen.getByRole('button', { name: 'Back' }))
    expect(await screen.findByText('Admin page')).toBeInTheDocument()
  })

  it('counts what waits and answers a pair', async () => {
    renderWithProviders(<SupermarketPricesAdminPage />)
    expect(await screen.findByText('To confirm: 2')).toBeInTheDocument()
    expect(screen.getByText('AI suggests: same product')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Same product' }))
    expect(supermarketAdminApi.answerPair).toHaveBeenCalledWith('p1', 'same')
  })

  it('offers both readings of a price, and takes the one chosen', async () => {
    renderWithProviders(<SupermarketPricesAdminPage />)
    expect(await screen.findByRole('button', { name: /Use .*49\.90/ })).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /Use .*43\.90/ }))
    expect(supermarketAdminApi.answerOffer).toHaveBeenCalledWith('o1', { use: true, price: '43.90' })
  })

  it('leaves an offer out', async () => {
    renderWithProviders(<SupermarketPricesAdminPage />)
    await userEvent.click(await screen.findByRole('button', { name: 'Leave out' }))
    expect(supermarketAdminApi.answerOffer).toHaveBeenCalledWith('o1', { use: false })
  })

  it('corrects an offer, refusing an empty name and a price that is not one', async () => {
    renderWithProviders(<SupermarketPricesAdminPage />)
    await userEvent.click(await screen.findByRole('button', { name: 'Correct' }))
    const dialog = screen.getByRole('dialog')
    const name = within(dialog).getByLabelText('Product')
    const price = within(dialog).getByLabelText('Price')
    await userEvent.clear(name)
    await userEvent.clear(price)
    await userEvent.type(price, '0')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Save' }))
    expect(within(dialog).getByText("Enter the product's name.")).toBeInTheDocument()
    expect(supermarketAdminApi.answerOffer).not.toHaveBeenCalled()
    await userEvent.type(name, 'Picanha Friboi')
    await userEvent.clear(price)
    await userEvent.type(price, '45.9')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Save' }))
    expect(supermarketAdminApi.answerOffer).toHaveBeenCalledWith(
      'o1', { use: true, name: 'Picanha Friboi', price: '45.90', unit: 'KG' },
    )
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })

  it('undoes what a rule joined', async () => {
    renderWithProviders(<SupermarketPricesAdminPage />)
    await userEvent.click(await screen.findByRole('button', { name: 'Latest answers' }))
    expect(screen.getByText('Joined for having the same name')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /^Undo/ }))
    expect(vi.mocked(supermarketAdminApi.undo).mock.calls[0][0]).toMatchObject({ kind: 'pair', id: 'p2' })
  })

  it('says how each supermarket stands and turns one off', async () => {
    renderWithProviders(<SupermarketPricesAdminPage />)
    expect(await screen.findByText(/^Offers read: 188/)).toBeInTheDocument()
    expect(screen.getByText(/the flyer reader did not answer/)).toBeInTheDocument()
    expect(screen.getByText('Flyers read: 12 · Still to read: 3')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('switch', { name: 'Collect prices: Costa' }))
    expect(vi.mocked(supermarketAdminApi.save).mock.calls[0][0]).toEqual({ markets: { costa: false } })
  })

  it('turns the whole collection off', async () => {
    renderWithProviders(<SupermarketPricesAdminPage />)
    await userEvent.click(await screen.findByRole('switch', { name: 'Collect every day' }))
    expect(vi.mocked(supermarketAdminApi.save).mock.calls[0][0]).toEqual({ collect: false })
  })

  it('only shows the choices on a managed instance', async () => {
    flags.managedInstance = true
    renderWithProviders(<SupermarketPricesAdminPage />)
    expect(await screen.findByRole('switch', { name: 'Collect every day' })).toBeDisabled()
  })

  it('says there is nothing to confirm, and when it could not be read', async () => {
    vi.mocked(supermarketAdminApi.get).mockResolvedValue({ ...state, pairs: [], offers: [], answered: [] })
    const { unmount } = renderWithProviders(<SupermarketPricesAdminPage />)
    expect(await screen.findByText('Nothing to confirm.')).toBeInTheDocument()
    unmount()
    vi.mocked(supermarketAdminApi.get).mockRejectedValue(new Error('down'))
    renderWithProviders(<SupermarketPricesAdminPage />)
    expect(await screen.findByRole('alert')).toBeInTheDocument()
  })

  it('asks nothing where the feature is off', () => {
    flags.supermarketPricesEnabled = false
    renderWithProviders(<SupermarketPricesAdminPage />)
    expect(supermarketAdminApi.get).not.toHaveBeenCalled()
  })
})
