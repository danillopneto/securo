import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, screen, waitFor, within } from '@testing-library/react'

import type { Listing, PriceCheck } from '@/lib/price-check'
import PriceComparePage from '@/pages/price-compare'
import { renderWithProviders } from '@/test/utils'

const { client, flags, reader, toast, workspace } = vi.hoisted(() => ({
  flags: { isLoading: false },
  client: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() },
  reader: { available: true, enabled: true, status: { enabled: true, vision: 'yes' }, isLoading: false },
  toast: { success: vi.fn(), error: vi.fn() },
  workspace: { canWrite: true, hasModule: () => true },
}))

vi.mock('sonner', () => ({ toast }))
vi.mock('@/lib/api', () => ({ default: client }))
vi.mock('@/hooks/use-document-extraction', async (original) => ({
  ...(await original<typeof import('@/hooks/use-document-extraction')>()),
  useDocumentAiStatus: () => reader,
}))
vi.mock('@/hooks/use-feature-flags', () => ({ useFeatureFlags: () => flags }))
vi.mock('@/hooks/use-display-locale', () => ({ useDisplayLocale: () => 'en-US', useDateLocale: () => 'en-US' }))
vi.mock('@/hooks/use-privacy-mode', () => ({ usePrivacyMode: () => ({ mask: (value: string) => value }) }))
vi.mock('@/contexts/workspace-context', () => ({ useWorkspace: () => workspace }))

const PRODUCT = { name: 'Sabão líquido', brand: 'Omo', line: 'Lavagem Perfeita', size: '3 L' }

function listing(shop: string, price: string, over: Partial<Listing> = {}): Listing {
  return {
    title: `Omo 3L ${shop}`, shop, price, unit_price: null, unit: null, units: null, each: null,
    url: 'https://www.google.com.br/search?q=x', thumbnail: 'https://encrypted-tbn1.gstatic.com/shopping?q=x',
    verdict: 'same', cheapest: false, suspicious: false, ...over,
  }
}

function check(over: Partial<PriceCheck> = {}): PriceCheck {
  return {
    id: 'c-1', status: 'done', error_code: null, product: PRODUCT, store_price: '44.90', store_unit_price: '14.97',
    unit: 'L', past: [], searched_at: '2026-03-10T17:32:00Z',
    same: [
      listing('Loja B', '34.99', { cheapest: true, unit_price: '11.66', unit: 'L' }),
      ...['Loja C', 'Loja D', 'Loja E', 'Loja F'].map((shop, index) => listing(shop, `${40 + index}.00`)),
      listing('Loja Z', '9.90', { suspicious: true }),
    ],
    packs: [], others: [], has_photo: false, created_at: '2026-03-10T17:30:00Z', ...over,
  }
}

let current: PriceCheck
let key = { has_key: true, invalid: false, can_store_secrets: true }
let recent: unknown[] = []
const refusal = (code: string, status = 409) => ({ response: { status, data: { detail: { code } } } })

beforeEach(() => {
  vi.clearAllMocks()
  workspace.canWrite = true
  reader.enabled = true
  reader.isLoading = false
  flags.isLoading = false
  current = check()
  key = { has_key: true, invalid: false, can_store_secrets: true }
  recent = []
  URL.createObjectURL = vi.fn(() => 'blob:photo')
  URL.revokeObjectURL = vi.fn()
  client.get.mockImplementation(async (url: string) => {
    if (url === '/price-checks') return { data: recent }
    if (url === '/price-checks/key') return { data: key }
    if (url === '/price-checks/key/usage') return { data: { searches_left: 229, error_code: null } }
    if (url.endsWith('/photo')) return { data: new Blob(['x']) }
    if (url.startsWith('/price-checks/')) return { data: current }
    throw new Error(`unexpected ${url}`)
  })
})

const open = (id?: string) => renderWithProviders(<PriceComparePage />, { route: id ? `/price-compare?check=${id}` : '/price-compare' })

describe('the key', () => {
  it('is asked for first, saved once and not kept on the screen', async () => {
    key = { ...key, has_key: false }
    client.put.mockImplementation(async () => {
      key = { ...key, has_key: true }
      return { data: undefined }
    })
    const { user } = open()
    const input = await screen.findByLabelText('Your key')
    expect(input).toHaveAttribute('type', 'password')
    expect(screen.getByRole('link', { name: 'serpapi.com' })).toHaveAttribute('rel', 'noopener noreferrer')
    expect(screen.queryByRole('button', { name: 'Take a photo' })).not.toBeInTheDocument()
    await user.type(input, ' abc123 ')
    await user.click(screen.getByRole('button', { name: 'Save key' }))
    expect(client.put).toHaveBeenCalledWith('/price-checks/key', { key: 'abc123' })
    expect(await screen.findByRole('button', { name: 'Take a photo' })).toBeInTheDocument()
    expect(await screen.findByText('Searches left this month: 229')).toBeInTheDocument()
  })

  it('says when it is refused, and can be removed later', async () => {
    client.put.mockRejectedValue(refusal('key_rejected', 400))
    client.delete.mockResolvedValue({})
    const { user } = open()
    await user.click(await screen.findByRole('button', { name: 'Change my key' }))
    await user.type(screen.getByLabelText('Your key'), 'bad')
    await user.click(screen.getByRole('button', { name: 'Save key' }))
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('SerpApi refused the key. Check it and paste it again.'))
    await user.click(screen.getByRole('button', { name: 'Remove my key' }))
    await waitFor(() => expect(client.delete).toHaveBeenCalledWith('/price-checks/key'))
  })
})

describe('starting', () => {
  it('reads the photo, keeps showing it, and compares what was confirmed', async () => {
    client.post.mockImplementation(async (url: string) =>
      ({ data: url.endsWith('/photo') ? check({ status: 'reading', product: null, store_price: null, same: [], past: null }) : check() }))
    current = check({ status: 'read', same: [], past: null, searched_at: null })
    const { user } = open()
    fireEvent.change(await screen.findByLabelText('Choose a photo', { selector: 'input' }), {
      target: { files: [new File(['x'], 'p.jpg', { type: 'image/jpeg' })] },
    })
    expect(await screen.findByLabelText('Product', undefined, { timeout: 4000 })).toHaveValue('Sabão líquido')
    expect(screen.getByAltText('Photo of the product')).toHaveAttribute('src', 'blob:photo')
    expect(screen.getByLabelText('Price in this shop')).toHaveValue('44.90')
    await user.clear(screen.getByLabelText('Size or quantity'))
    await user.type(screen.getByLabelText('Size or quantity'), '5 L')
    await user.click(screen.getByRole('button', { name: 'Compare prices' }))
    expect(client.post).toHaveBeenLastCalledWith('/price-checks/c-1/compare', { ...PRODUCT, size: '5 L', store_price: '44.90' })
    expect(await screen.findByRole('heading', { name: 'Online is R$9.91 cheaper' })).toBeInTheDocument()
    expect(screen.getByAltText('Photo of the product')).toBeInTheDocument()
  })

  it('leaves the camera to touch screens, where it opens one', async () => {
    open()
    // jsdom applies no style sheet: the class is what hides it on a computer.
    expect(await screen.findByRole('button', { name: 'Take a photo' })).toHaveClass('pointer-fine:hidden')
    expect(screen.getByRole('button', { name: 'Choose a photo' })).not.toHaveClass('pointer-fine:hidden')
  })

  it('refuses a file that is no photo without sending it', async () => {
    open()
    fireEvent.change(await screen.findByLabelText('Choose a photo', { selector: 'input' }), {
      target: { files: [new File(['x'], 'p.pdf', { type: 'application/pdf' })] },
    })
    expect(toast.error).toHaveBeenCalledWith('Only PNG, JPEG and WebP photos can be read.')
    expect(client.post).not.toHaveBeenCalled()
  })

  it('takes a product typed by hand, and refuses a price that is none', async () => {
    client.post.mockResolvedValue({ data: check() })
    const { user } = open()
    await user.type(await screen.findByLabelText('Or type the product'), 'Omo 3L')
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.type(screen.getByLabelText('Price in this shop'), 'abc')
    await user.click(screen.getByRole('button', { name: 'Compare prices' }))
    expect(toast.error).toHaveBeenCalledWith('Enter a valid price, or leave it empty.')
    await user.clear(screen.getByLabelText('Price in this shop'))
    await user.click(screen.getByRole('button', { name: 'Compare prices' }))
    expect(client.post).toHaveBeenCalledWith('/price-checks', { name: 'Omo 3L', brand: null, line: null, size: null, store_price: null })
  })

  it('says why a photo could not be read, and lets another be sent', async () => {
    current = check({ status: 'failed', error_code: 'no_product', product: null, same: [], past: null })
    open('c-1')
    expect(await screen.findByRole('alert')).toHaveTextContent('No product could be identified.')
    expect(screen.getByRole('button', { name: 'Take a photo' })).toBeInTheDocument()
  })

  it('opens a recent check', async () => {
    recent = [{ id: 'c-1', label: 'Sabão Omo 3 L', cheapest: '34.99', updated_at: '2026-03-10T17:32:00Z' }]
    const { user } = open()
    await user.click(await screen.findByRole('button', { name: /^Sabão Omo 3 L/ }))
    expect(await screen.findByRole('heading', { name: 'Online prices' })).toBeInTheDocument()
  })

  it('shows the photo of the recent checks that have one', async () => {
    const one = { label: 'Sabão Omo 3 L', cheapest: null, has_photo: true, updated_at: '2026-03-10T17:32:00Z' }
    recent = [{ ...one, id: 'c-1' }, { ...one, id: 'c-2', label: 'Arroz 5 kg', has_photo: false }]
    open()
    const row = await screen.findByRole('button', { name: /^Sabão Omo 3 L/ })
    await waitFor(() => expect(row.querySelector('img')).toHaveAttribute('src', 'blob:photo'))
    expect(client.get).toHaveBeenCalledWith('/price-checks/c-1/photo', { responseType: 'blob', params: { thumbnail: true } })
    expect(screen.getByRole('button', { name: /^Arroz 5 kg/ }).querySelector('img')).toBeNull()
    expect(client.get).not.toHaveBeenCalledWith('/price-checks/c-2/photo', expect.anything())
  })
})

describe('the result', () => {
  it('lists prices with safe links and pictures, doubtful ones marked', async () => {
    const { user } = open('c-1')
    const online = await screen.findByRole('region', { name: 'Online prices' })
    const link = within(online).getByRole('link', { name: 'Loja B' })
    expect(link).toHaveAttribute('rel', 'noopener noreferrer')
    expect(link.closest('li')).toHaveTextContent('Cheapest')
    const picture = link.closest('li')!.querySelector('img')!
    expect(picture).toHaveAttribute('referrerpolicy', 'no-referrer')
    fireEvent.error(picture)
    expect(link.closest('li')!.querySelector('img')).toBeNull()
    expect(within(online).queryByText('Loja Z')).not.toBeInTheDocument()
    await user.click(within(online).getByRole('button', { name: 'Show 1 more' }))
    expect(within(online).getByText('Loja Z').closest('li')).toHaveTextContent('Doubtful price: check it')
  })

  it('says what each item of a kit costs', async () => {
    current = check({ store_price: '34.78', store_unit_price: '0.70', unit: 'un',
      same: [listing('Loja B', '61.65', { cheapest: true, unit_price: '1.23', unit: 'un' })] })
    open('c-1')
    const online = await screen.findByRole('region', { name: 'Online prices' })
    expect(online).toHaveTextContent('R$1.23 each')
    expect(screen.getByText('R$0.70 each')).toBeInTheDocument()
  })

  it('keeps the cheapest in sight when other shops come before it', async () => {
    current = check({
      same: [
        ...['Amazon', 'Amazon.com.br', 'Mercado Livre', 'Shopee', 'shopee.com.br'].map((shop, index) => listing(shop, `${40 + index}.00`)),
        listing('Loja B', '34.99', { cheapest: true }), listing('Loja C', '50.00'),
      ],
      packs: [
        listing('Shopee', '100.00', { verdict: 'pack', units: 2, each: '50.00' }),
        listing('Loja P', '90.00', { verdict: 'pack', units: 3, each: '30.00' }),
      ],
    })
    const { user } = open('c-1')
    const online = await screen.findByRole('region', { name: 'Online prices' })
    const shops = () => within(online).getAllByRole('link').map((link) => link.textContent)
    expect(shops()).toEqual(['Amazon', 'Amazon.com.br', 'Mercado Livre', 'Shopee', 'shopee.com.br', 'Loja B'])
    expect(screen.getByText('Packs (2), from R$30.00 each')).toBeInTheDocument()
    await user.click(within(online).getByRole('button', { name: 'Show 1 more' }))
    expect(shops()).toHaveLength(7)
    expect(within(online).queryByRole('button', { name: /more$/ })).not.toBeInTheDocument()
  })

  it('shows what was paid before, packs by unit, and uncertain ones apart', async () => {
    current = check({
      past: [{ shop: 'Mercado Girassol', date: '2026-02-01', description: 'OMO LAV PERF 3L', price: '39.90', currency: 'BRL', unit_price: '13.30', unit: 'L', lowest: true }],
      packs: [listing('Loja P', '90.00', { verdict: 'pack', units: 3, each: '30.00', unit_price: '10.00', unit: 'L' })],
      others: [listing('Loja V', '20.00', { verdict: 'variant', unit_price: '6.67', unit: 'L' }), listing('Loja U', '21.00', { verdict: 'unsure' })],
    })
    open('c-1')
    const past = await screen.findByRole('region', { name: 'You have bought it before' })
    expect(past).toHaveTextContent('Mercado Girassol')
    expect(past).toHaveTextContent('2/1/2026 · OMO LAV PERF 3L')
    expect(past).toHaveTextContent('Lowest price paid')
    expect(screen.getByText('Packs (1), from R$30.00 each')).toBeInTheDocument()
    expect(screen.getByText('3 units · R$90.00 in total')).toBeInTheDocument()
    expect(screen.getByText('Similar, but different or uncertain (2)')).toBeInTheDocument()
    expect(screen.getByText('another version')).toBeInTheDocument()
    expect(screen.getByText('Loja P').closest('li')).toHaveTextContent('R$30.00eachR$10.00/L')
    expect(screen.getByText('Loja V').closest('li')).toHaveTextContent('R$6.67/L')
  })

  it('searches again only when asked, as a fresh search', async () => {
    client.post.mockResolvedValue({ data: check({ status: 'comparing' }) })
    const { user } = open('c-1')
    await user.click(await screen.findByRole('button', { name: 'Search again' }))
    expect(client.post).toHaveBeenCalledWith('/price-checks/c-1/compare', { ...PRODUCT, store_price: '44.90', fresh: true })
    expect(await screen.findByRole('heading', { name: 'Looking for prices…' })).toBeInTheDocument()
  })

  it('retries a failed comparison without spending another search', async () => {
    current = check({ status: 'failed', error_code: 'provider_error' })
    client.post.mockResolvedValue({ data: check() })
    const { user } = open('c-1')
    await user.click(await screen.findByRole('button', { name: 'Retry' }))
    expect(client.post.mock.calls[0][1].fresh).toBe(false)
  })

  it('without searches left, says so and offers the key', async () => {
    current = check({ error_code: 'quota_exhausted', same: [], searched_at: null })
    open('c-1')
    expect(await screen.findByRole('alert')).toHaveTextContent('no searches left this month')
    expect(screen.getByRole('heading', { name: 'No online prices yet' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Change my key' })).toBeInTheDocument()
    // Never bought: nothing is said about it.
    expect(screen.queryByText('You have bought it before')).not.toBeInTheDocument()
  })
})

describe('what was kept', () => {
  it('shows the photo kept with a check opened again', async () => {
    current = check({ has_photo: true })
    open('c-1')
    expect(await screen.findByAltText('Photo of the product')).toHaveAttribute('src', 'blob:photo')
    expect(client.get).toHaveBeenCalledWith('/price-checks/c-1/photo', { responseType: 'blob' })
  })

  it('opens the photo large, closer at a click and back at another', async () => {
    current = check({ has_photo: true })
    const { user } = open('c-1')
    await user.click(await screen.findByRole('button', { name: 'View: Photo of the product' }))
    const dialog = await screen.findByRole('dialog', { name: 'Photo of the product' })
    const zoom = within(dialog).getByRole('button', { name: 'Zoom in' })
    expect(within(zoom).getByRole('img')).toHaveAttribute('src', 'blob:photo')
    for (const pressed of ['true', 'false']) {
      await user.click(zoom)
      expect(zoom).toHaveAttribute('aria-pressed', pressed)
    }
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('asks for no photo where there is none', async () => {
    open('c-1')
    await screen.findByRole('region', { name: 'Online prices' })
    expect(client.get).not.toHaveBeenCalledWith('/price-checks/c-1/photo', expect.anything())
  })

  it('deletes a recent check only once it is confirmed', async () => {
    recent = [{ id: 'c-1', label: 'Sabão Omo 3 L', cheapest: '34.99', updated_at: '2026-03-10T17:32:00Z' }]
    client.delete.mockImplementation(async () => { recent = []; return {} })
    const { user } = open()
    const bin = () => screen.findByRole('button', { name: 'Delete: Sabão Omo 3 L' })
    await user.click(await bin())
    expect(screen.getByRole('dialog')).toHaveTextContent('Every check of “Sabão Omo 3 L”')
    await user.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(client.delete).not.toHaveBeenCalled()
    await user.click(await bin())
    await user.click(screen.getByRole('button', { name: 'Delete' }))
    expect(client.delete).toHaveBeenCalledWith('/price-checks/c-1')
    await waitFor(() => expect(screen.queryByText('Sabão Omo 3 L')).not.toBeInTheDocument())
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('offers no deletion to who only reads', async () => {
    workspace.canWrite = false
    recent = [{ id: 'c-1', label: 'Sabão Omo 3 L', cheapest: '34.99', updated_at: '2026-03-10T17:32:00Z' }]
    open()
    await screen.findByText('Sabão Omo 3 L')
    expect(screen.queryByRole('button', { name: /^Delete/ })).not.toBeInTheDocument()
  })
})

describe('going back', () => {
  const back = () => screen.getByRole('button', { name: 'Back' })

  it('leaves a result for the start, which has nothing to go back to', async () => {
    recent = [{ id: 'c-1', label: 'Sabão Omo 3 L', cheapest: '34.99', updated_at: '2026-03-10T17:32:00Z' }]
    const { user } = open('c-1')
    await screen.findByRole('region', { name: 'Online prices' })
    await user.click(back())
    expect(await screen.findByRole('button', { name: /^Sabão Omo 3 L/ })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Back' })).not.toBeInTheDocument()
  })

  it('leaves a photo still being read', async () => {
    current = check({ status: 'reading', product: null, same: [], past: null })
    const { user } = open('c-1')
    await screen.findByText('Reading the photo…')
    await user.click(back())
    expect(await screen.findByRole('button', { name: 'Take a photo' })).toBeInTheDocument()
  })

  it('leaves a typed product for the start', async () => {
    const { user } = open()
    await user.type(await screen.findByLabelText('Or type the product'), 'Omo 3L')
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    await user.click(back())
    expect(await screen.findByRole('button', { name: 'Take a photo' })).toBeInTheDocument()
    expect(client.post).not.toHaveBeenCalled()
  })

  it('leaves a correction, and the key, for the result', async () => {
    current = check({ error_code: 'quota_exhausted' })
    const { user } = open('c-1')
    await user.click(await screen.findByRole('button', { name: 'Correct product' }))
    expect(screen.getByLabelText('Product')).toHaveValue('Sabão líquido')
    await user.click(back())
    await user.click(await screen.findByRole('button', { name: 'Change my key' }))
    expect(screen.getByLabelText('Your key')).toBeInTheDocument()
    await user.click(back())
    expect(await screen.findByRole('region', { name: 'Online prices' })).toBeInTheDocument()
    expect(client.post).not.toHaveBeenCalled()
  })
})

it('lets a viewer read, with nothing to search or change', async () => {
  workspace.canWrite = false
  open('c-1')
  expect(await screen.findByRole('heading', { name: 'Online prices' })).toBeInTheDocument()
  for (const name of ['Search again', 'Correct product', 'New comparison']) {
    expect(screen.queryByRole('button', { name })).not.toBeInTheDocument()
  }
  expect(client.get).not.toHaveBeenCalledWith('/price-checks/key')
  expect(screen.getAllByRole('button', { name: 'Back' })).toHaveLength(1)
})

describe('while it loads', () => {
  const never = (address: string) => {
    const answer = client.get.getMockImplementation()!
    client.get.mockImplementation((url: string) => (url === address ? new Promise(() => {}) : answer(url)))
  }

  it.each([
    ['the key', undefined, () => never('/price-checks/key')],
    ['a check', 'c-1', () => never('/price-checks/c-1')],
    ['the recent checks of who only reads', undefined, () => { workspace.canWrite = false; never('/price-checks') }],
    ['the reader', undefined, () => { reader.isLoading = true }],
    ['the features', undefined, () => { flags.isLoading = true }],
  ])('says so, and offers nothing yet: %s', async (_, id, hold) => {
    hold()
    open(id)
    expect(await screen.findByRole('status')).toHaveTextContent('Loading...')
    expect(screen.queryByRole('button', { name: 'Take a photo' })).not.toBeInTheDocument()
  })
})

it('says when no reader is set up', async () => {
  reader.enabled = false
  open()
  expect(await screen.findByRole('status')).toHaveTextContent('Document reading is not set up')
})
