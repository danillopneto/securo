import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'

// The page loads it on demand; loaded here, the first test does not wait for it.
import '@/components/payout-chart'
import PayoutsPage from '@/pages/payouts'
import { currentMonth, shiftMonth } from '@/lib/month-utils'
import { renderWithProviders, t } from '@/test/utils'

const { client, workspace, collection } = vi.hoisted(() => ({
  client: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() },
  workspace: { canWrite: true },
  collection: { activeCollection: null as { id: string; account_ids: string[]; wallet_ids: string[] } | null },
}))

vi.mock('@/lib/api', () => ({ default: client, assets: { list: vi.fn().mockResolvedValue([]) } }))
vi.mock('@/hooks/use-display-locale', () => ({
  useDisplayLocale: () => 'en-US',
  useDateLocale: () => 'en-US',
  useDisplayLocaleSettled: () => true,
}))
vi.mock('@/hooks/use-privacy-mode', () => ({ usePrivacyMode: () => ({ mask: (value: string) => value }) }))
vi.mock('@/contexts/auth-context', () => ({ useAuth: () => ({ user: { id: 'ana' } }) }))
vi.mock('@/contexts/collection-filter-context', () => ({ useCollectionFilter: () => collection }))
vi.mock('@/contexts/workspace-context', () => ({ useWorkspace: () => workspace }))

const now = currentMonth()
const FUND = {
  id: 'p1', user_id: 'ana', date: `${now}-01`, kind: 'yield', code: 'ABCD11', name: 'ABCD11 - A FUND',
  asset_class: 'reit', asset_id: null, is_held: false, amount: '10.50', tax: '0.00', before_tax: false, currency: 'BRL',
  amount_primary: '10.50', quantity: null, unit_amount: null, institution: null, notes: null, source: 'b3',
}
const ETF = {
  ...FUND, id: 'p2', user_id: 'bia', date: `${shiftMonth(now, -1)}-05`, kind: 'dividend', code: 'XYZ', name: 'XYZ - AN ETF',
  asset_class: 'etf', amount: '7.00', tax: '3.00', currency: 'USD', amount_primary: '35.00', source: 'manual',
}
const PEOPLE = [{ user_id: 'ana', name: 'Ana' }, { user_id: 'bia', name: 'Bia' }]
const PREVIEW = {
  files: [{ name: 'b3.xlsx', source: 'b3', error: null, first: '2026-01-01', last: '2026-01-31', payouts: 3 }],
  new_count: 2, existing_count: 1, totals: [{ currency: 'BRL', amount: '20.00' }],
  unread: [{ kind: 'New Event', count: 1, total: '5' }], duplicates: [], year_gaps: [],
}

const answer = (items: unknown[], people = PEOPLE, to_review: unknown[] = [], to_place: unknown[] = []) =>
  client.get.mockImplementation((url: string) => Promise.resolve({
    data: url === '/payouts' ? { primary_currency: 'BRL', people, items, to_review, to_place }
      : url === '/payouts/assets' ? { primary_currency: 'BRL', people, items: [] } : [],
  }))
/** The chart's legend names the assets too. */
const table = () => within(screen.getByRole('table'))
const rowOf = async (code: string) => (await within(await screen.findByRole('table')).findByText(code)).closest('tr') as HTMLElement
const period = (label: string) => userEvent.click(screen.getByRole('button', { name: label }))
/** The page opens on what each asset pays; these tests are about the history. */
const renderHistory = async () => {
  renderWithProviders(<PayoutsPage />)
  await userEvent.click(await screen.findByRole('tab', { name: t('payouts.historyTab') }))
}
/** The history opens on this month; most tests want last month's payout too. */
const renderYear = async () => {
  await renderHistory()
  await rowOf('ABCD11')
  await period(t('reports.range1y'))
}
/** Beside the chart's title. */
const periodTotal = () => screen.getByText(new RegExp(t('payouts.periodTotal')), { selector: 'p' })
const choose = async (label: string, option: string) => {
  await userEvent.click(screen.getByRole('button', { name: t('stockMarket.filters') }))
  await userEvent.click(await screen.findByRole('menuitem', { name: new RegExp(label) }))
  await userEvent.click(await screen.findByRole('menuitemcheckbox', { name: option }))
  await userEvent.keyboard('{Escape}{Escape}')
}

beforeEach(() => {
  vi.clearAllMocks()
  workspace.canWrite = true
  collection.activeCollection = null
  answer([FUND, ETF])
})

describe('Payouts page', () => {
  it('lists each payout with its person, its own currency and the tax', async () => {
    await renderYear()
    const etf = await rowOf('XYZ')
    expect(within(etf).getByText('$7.00')).toBeVisible()
    expect(within(etf).getByText('R$35.00')).toBeVisible()
    expect(within(etf).getByText(t('payouts.taxWithheld', { amount: '$3.00' }))).toBeVisible()
    expect(within(etf).getByText('Bia')).toBeVisible()
    expect(within(await rowOf('ABCD11')).getByText('A FUND')).toBeVisible()
    expect(periodTotal()).toHaveTextContent('R$45.50')
  })

  it('says what each asset paid under the chart, and follows the month picked', async () => {
    await renderYear()
    const legend = screen.getByRole('list', { name: t('assets.colAsset') })
    const rows = () => within(legend).getAllByRole('listitem').map((row) => row.textContent)
    expect(rows()).toEqual(['XYZR$35.00', 'ABCD11R$10.50'])
    const [first] = within(screen.getByRole('table')).getAllByRole('button', { pressed: false })
    await userEvent.click(first)
    expect(rows()).toEqual(['ABCD11R$10.50'])
  })

  it('says when an amount is before income tax', async () => {
    answer([FUND, { ...FUND, id: 'p3', code: 'CDB1', name: 'CDB - CDB1 - BANK', kind: 'interest', before_tax: true }])
    await renderHistory()
    expect(within(await rowOf('CDB1')).getByText(t('payouts.beforeTax'))).toBeVisible()
    expect(within(await rowOf('ABCD11')).queryByText(t('payouts.beforeTax'))).not.toBeInTheDocument()
    expect(screen.getByText(t('payouts.beforeTaxNote'))).toBeVisible()
  })

  it('filters by person, and the totals follow', async () => {
    await renderYear()
    await rowOf('XYZ')
    await choose(t('payouts.person'), 'Ana')
    expect(table().queryByText('XYZ')).not.toBeInTheDocument()
    expect(periodTotal()).toHaveTextContent('R$10.50')
    expect(screen.getByRole('status')).toHaveTextContent(t('payouts.filteredCount', { shown: 1, total: 2 }))
    // The chip takes its filter off.
    await userEvent.click(screen.getByRole('button', { name: new RegExp(`${t('payouts.person')}:.*Ana`) }))
    expect(table().getByText('XYZ')).toBeInTheDocument()
  })

  it('names the wallet under the person, and nothing for what is in none', async () => {
    answer([{ ...FUND, wallets: ['Broker A'] }, { ...ETF, wallets: [] }])
    await renderYear()
    const personCell = async (code: string) => within(await rowOf(code)).getAllByRole('cell')[3]
    expect(await personCell('ABCD11')).toHaveTextContent(/^AnaBroker A$/)
    expect(await personCell('XYZ')).toHaveTextContent(/^Bia$/)
  })

  it('filters by wallet, with what is in none as a choice', async () => {
    answer([{ ...FUND, wallets: ['Broker A'] }, { ...ETF, wallets: [] }])
    await renderYear()
    await choose(t('assets.wallet'), 'Broker A')
    expect(table().queryByText('XYZ')).not.toBeInTheDocument()
    expect(periodTotal()).toHaveTextContent('R$10.50')
    await userEvent.click(screen.getByRole('button', { name: new RegExp(`${t('assets.wallet')}:.*Broker A`) }))
    await choose(t('assets.wallet'), t('assets.noWallet'))
    expect(table().queryByText('ABCD11')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: new RegExp(`${t('assets.wallet')}:.*${t('assets.noWallet')}`) })).toBeVisible()
  })

  it('filters both tabs by currency', async () => {
    await renderYear()
    await rowOf('XYZ')
    await choose(t('assets.currency'), 'USD')
    expect(table().queryByText('ABCD11')).not.toBeInTheDocument()
    expect(periodTotal()).toHaveTextContent('R$35.00')
    await userEvent.click(screen.getByRole('tab', { name: t('payouts.assetsTab') }))
    await userEvent.click(screen.getByRole('tab', { name: t('payouts.historyTab') }))
    expect(screen.getByRole('button', { name: new RegExp(`${t('assets.currency')}:.*USD`) })).toBeVisible()
  })

  it('asks for the active collection only, and says when it has nothing', async () => {
    collection.activeCollection = { id: 'c1', account_ids: [], wallet_ids: ['w1'] }
    answer([])
    await renderHistory()
    expect(await screen.findByText(t('payouts.emptyCollection'))).toBeVisible()
    expect(client.get).toHaveBeenCalledWith('/payouts', { params: { collection_id: 'c1' } })
  })

  it('opens on what each asset pays, and both tabs share the filter', async () => {
    renderWithProviders(<PayoutsPage />)
    expect(await screen.findByText(t('payouts.emptyAssets'))).toBeVisible()
    expect(client.get).toHaveBeenCalledWith('/payouts/assets', { params: {} })
    expect(screen.getAllByRole('tab').map((tab) => tab.textContent)).toEqual([t('payouts.assetsTab'), t('payouts.historyTab')])
    await userEvent.click(screen.getByRole('tab', { name: t('payouts.historyTab') }))
    await userEvent.type(screen.getByPlaceholderText(t('stockMarket.searchPlaceholder')), 'abc')
    await userEvent.click(screen.getByRole('tab', { name: t('payouts.assetsTab') }))
    await userEvent.click(screen.getByRole('tab', { name: t('payouts.historyTab') }))
    expect(screen.getByPlaceholderText(t('stockMarket.searchPlaceholder'))).toHaveValue('abc')
  })

  it('says how many more rows the button brings', async () => {
    answer(Array.from({ length: 130 }, (_, i) => ({ ...FUND, id: `n${i}`, code: `N${i}` })))
    await renderHistory()
    await userEvent.click(await screen.findByRole('button', { name: t('common.showMore', { count: 30 }) }))
    expect(table().getByText('N129')).toBeInTheDocument()
  })

  it('adds up two values of one filter', async () => {
    answer([FUND, ETF, { ...FUND, id: 'p4', code: 'CDB1', name: 'CDB1', kind: 'interest', asset_class: 'fixed_income' }])
    await renderYear()
    await rowOf('XYZ')
    await choose(t('payouts.kind'), t('payouts.kinds.yield'))
    expect(table().queryByText('CDB1')).not.toBeInTheDocument()
    await choose(t('payouts.kind'), t('payouts.kinds.interest'))
    expect(table().getByText('CDB1')).toBeInTheDocument()
    expect(table().getByText('ABCD11')).toBeInTheDocument()
    expect(table().queryByText('XYZ')).not.toBeInTheDocument()
  })

  it('opens on this month, and steps to the one before', async () => {
    await renderHistory()
    await rowOf('ABCD11')
    expect(table().queryByText('XYZ')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: t('reports.periodNext') })).toBeDisabled()
    await period(t('reports.periodPrev'))
    expect(table().getByText('XYZ')).toBeInTheDocument()
    expect(table().queryByText('ABCD11')).not.toBeInTheDocument()
    await period(t('reports.periodNext'))
    expect(table().getByText('ABCD11')).toBeInTheDocument()
  })

  it('shows one year or the whole history', async () => {
    answer([FUND, { ...ETF, date: '2019-03-05' }])
    await renderHistory()
    await rowOf('ABCD11')
    await period(t('reports.year'))
    await userEvent.click(await screen.findByRole('button', { name: '2019' }))
    expect(table().getByText('XYZ')).toBeInTheDocument()
    expect(table().queryByText('ABCD11')).not.toBeInTheDocument()
    await period(`${t('reports.year')} 2019`)
    await userEvent.click(await screen.findByRole('button', { name: t('payouts.allTime') }))
    expect(table().getByText('ABCD11')).toBeInTheDocument()
    expect(table().getByText('XYZ')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: t('reports.periodPrev') })).toBeDisabled()
  })

  it('narrows the list to one month and back', async () => {
    await renderYear()
    await rowOf('XYZ')
    const [first] = within(screen.getByRole('table')).getAllByRole('button', { pressed: false })
    await userEvent.click(first)
    expect(table().queryByText('XYZ')).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: new RegExp(t('transactions.filtersBar.clearSelection')) }))
    expect(table().getByText('XYZ')).toBeInTheDocument()
  })

  it('edits only what was typed, and asks before deleting', async () => {
    client.delete.mockResolvedValue({})
    await renderYear()
    await rowOf('XYZ')
    expect(screen.getByRole('button', { name: `${t('common.edit')}: XYZ` })).toBeVisible()
    expect(screen.queryByRole('button', { name: `${t('common.edit')}: ABCD11` })).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: `${t('common.delete')}: ABCD11` }))
    expect(client.delete).not.toHaveBeenCalled()
    const dialog = await screen.findByRole('dialog')
    expect(dialog).toHaveTextContent(t('payouts.deleteImportedHint'))
    await userEvent.click(within(dialog).getByRole('button', { name: t('common.delete') }))
    await waitFor(() => expect(client.delete).toHaveBeenCalledWith('/payouts/p1'))
  })

  it('gives a viewer nothing to change', async () => {
    workspace.canWrite = false
    await renderYear()
    await rowOf('XYZ')
    expect(screen.queryByRole('button', { name: t('payouts.import') })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: `${t('common.delete')}: XYZ` })).not.toBeInTheDocument()
  })

  it('types a payout in for a code that is no asset', async () => {
    client.post.mockResolvedValue({ data: FUND })
    await renderYear()
    await rowOf('XYZ')
    await userEvent.click(screen.getByRole('button', { name: t('payouts.add') }))
    const dialog = await screen.findByRole('dialog')
    const save = within(dialog).getByRole('button', { name: t('common.save') })
    expect(save).toBeDisabled()
    await userEvent.click(within(dialog).getByRole('combobox', { name: t('assets.colAsset') }))
    await userEvent.type(await screen.findByPlaceholderText(t('payouts.searchAsset')), 'wxyz3')
    await userEvent.click(await screen.findByText(t('payouts.useCode', { code: 'WXYZ3' })))
    await userEvent.type(within(dialog).getByLabelText(t('payouts.received')), '12.34')
    await userEvent.click(save)
    await waitFor(() => expect(client.post).toHaveBeenCalledWith('/payouts', expect.objectContaining({
      asset_id: null, code: 'WXYZ3', user_id: 'ana', amount: 12.34, currency: 'BRL', kind: 'dividend',
    })))
  })

  const pickFile = async () => {
    await renderYear()
    await rowOf('XYZ')
    await userEvent.click(screen.getByRole('button', { name: t('payouts.import') }))
    const dialog = await screen.findByRole('dialog')
    fireEvent.change(within(dialog).getByLabelText(t('payouts.chooseFiles'), { selector: 'input' }), {
      target: { files: [new File(['x'], 'b3.xlsx')] },
    })
    return dialog
  }

  it('asks whose statement it is, shows what it brings, then imports', async () => {
    client.post.mockImplementation((url: string) => Promise.resolve({
      data: url.endsWith('/preview') ? PREVIEW : { created: 2, existing: 1 },
    }))
    const dialog = await pickFile()
    expect(client.post).not.toHaveBeenCalled()
    await userEvent.click(within(dialog).getByRole('combobox', { name: t('payouts.importPerson') }))
    await userEvent.click(await screen.findByRole('option', { name: 'Bia' }))
    expect(await within(dialog).findByText('R$20.00')).toBeVisible()
    expect(within(dialog).getByText(t('payouts.unread', { kind: 'New Event', total: 1 }))).toBeVisible()
    await userEvent.click(within(dialog).getByRole('button', { name: t('payouts.import') }))
    await waitFor(() => expect(client.post).toHaveBeenCalledWith('/payouts/import', expect.any(FormData)))
    const form = client.post.mock.calls.at(-1)?.[1] as FormData
    expect(form.get('user_id')).toBe('bia')
  })

  it('does not import when a file could not be read', async () => {
    answer([FUND, { ...ETF, user_id: 'ana' }], [PEOPLE[0]])
    client.post.mockResolvedValue({
      data: { ...PREVIEW, files: [{ ...PREVIEW.files[0], source: null, error: 'unknown_format' }] },
    })
    const dialog = await pickFile()
    expect(await within(dialog).findByText(t('payouts.errors.unknown_format'))).toBeVisible()
    expect(within(dialog).getByRole('button', { name: t('payouts.import') })).toBeDisabled()
  })

  describe('a bank credit the statement seems to contradict', () => {
    const DOUBT = { ...FUND, id: 'p9', date: `${now}-02`, amount: '10.40', source: 'bank', institution: 'Bank X' }
    const section = async () => screen.findByRole('region', { name: t('payouts.reviewTitle', { total: 1 }) })

    it('waits outside the list, next to what it looks like, until the person counts it', async () => {
      client.post.mockResolvedValue({ data: DOUBT })
      answer([FUND], PEOPLE, [DOUBT])
      renderWithProviders(<PayoutsPage />)
      const waiting = await section()
      expect(within(waiting).getByText('R$10.40')).toBeVisible()
      expect(within(waiting).getByText(/Already here: R\$10\.50/)).toBeVisible()

      await userEvent.click(within(waiting).getByRole('button', { name: new RegExp(t('payouts.reviewCount')) }))

      expect(client.post).toHaveBeenCalledWith('/payouts/p9/confirm')
      expect(client.delete).not.toHaveBeenCalled()
    })

    it('can be told it is not one', async () => {
      client.delete.mockResolvedValue({})
      answer([], PEOPLE, [DOUBT])
      renderWithProviders(<PayoutsPage />)
      const waiting = await section()
      expect(within(waiting).getByText(t('payouts.reviewMissing'))).toBeVisible()

      await userEvent.click(within(waiting).getByRole('button', { name: new RegExp(t('payouts.reviewIgnore')) }))

      expect(client.delete).toHaveBeenCalledWith('/payouts/p9')
    })

    it('is only shown to who cannot change it', async () => {
      workspace.canWrite = false
      answer([FUND], PEOPLE, [DOUBT])
      renderWithProviders(<PayoutsPage />)
      expect(within(await section()).queryByRole('button')).toBeNull()
    })
  })

  describe('an imported payout for units no trade explains', () => {
    const APART = { ...FUND, id: 'p8', quantity: '13.00000000', institution: 'Broker Y' }
    const section = async () => screen.findByRole('region', { name: t('payouts.placeTitle', { total: 1 }) })

    it.each([['payouts.placeYes', true], ['payouts.placeNo', false]])('takes the answer %s', async (label, in_holding) => {
      client.post.mockResolvedValue({ data: APART })
      answer([APART], PEOPLE, [], [APART])
      renderWithProviders(<PayoutsPage />)
      const waiting = await section()
      expect(within(waiting).getByText(t('payouts.placeFact', { institution: 'Broker Y', quantity: '13' }))).toBeVisible()

      await userEvent.click(within(waiting).getByRole('button', { name: new RegExp(t(label)) }))

      expect(client.post).toHaveBeenCalledWith('/payouts/p8/place', { in_holding })
    })

    it('is in the history all the same, and only shown to who cannot change it', async () => {
      workspace.canWrite = false
      answer([APART], PEOPLE, [], [APART])
      await renderHistory()
      expect(within(await section()).queryByRole('button')).toBeNull()
      expect(within(screen.getByRole('table')).getByText('ABCD11')).toBeVisible()
    })
  })

  it('says where a payout read from the bank came from, and that its credit will not bring it back', async () => {
    answer([{ ...FUND, source: 'bank' }])
    await renderHistory()
    const row = await rowOf('ABCD11')
    expect(within(row).getByText(new RegExp(t('payouts.sources.bank')))).toBeVisible()
    expect(within(row).queryByRole('button', { name: new RegExp(t('common.edit')) })).toBeNull()

    await userEvent.click(within(row).getByRole('button', { name: new RegExp(t('common.delete')) }))
    expect(await screen.findByText(t('payouts.deleteBankHint'))).toBeVisible()
  })
})
