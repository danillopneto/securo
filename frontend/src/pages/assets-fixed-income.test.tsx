import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, within } from '@testing-library/react'

import AssetsPage from '@/pages/assets'
import { renderWithProviders, t } from '@/test/utils'
import type { Asset } from '@/types'

const api = vi.hoisted(() => ({
  assets: { list: vi.fn(), archivedCount: vi.fn(), portfolioTrend: vi.fn(), values: vi.fn(), valueTrend: vi.fn() },
  assetGroups: { list: vi.fn() },
  currencies: { list: vi.fn() },
  fxRates: { status: vi.fn() },
}))

vi.mock('@/lib/api', () => api)
vi.mock('@/hooks/use-display-locale', () => ({
  useDisplayLocale: () => 'en-US',
  useDateLocale: () => 'en-US',
  useDisplayLocaleSettled: () => true,
}))
vi.mock('@/hooks/use-privacy-mode', () => ({
  usePrivacyMode: () => ({ mask: (value: string) => value, privacyMode: false }),
}))
vi.mock('@/hooks/use-timezone', () => ({ useEffectiveTimezone: () => 'UTC' }))
vi.mock('@/contexts/auth-context', () => ({
  useAuth: () => ({ user: { is_superuser: false, preferences: { currency_display: 'USD' } } }),
}))
vi.mock('@/contexts/workspace-context', () => ({
  useWorkspace: () => ({ canWrite: false }),
}))
vi.mock('@/contexts/collection-filter-context', () => ({
  useCollectionFilter: () => ({ activeWalletIds: null }),
}))
vi.mock('@/lib/page-chat-context', () => ({
  useRegisterPageChatContext: () => {},
}))

function holding(id: string, name: string, currentValue: number, over: Partial<Asset> = {}): Asset {
  return {
    id, user_id: 'user-1', name, type: 'other', currency: 'USD',
    units: null, valuation_method: 'manual', purchase_date: null, purchase_price: null,
    sell_date: null, sell_price: null, is_sold: false, growth_type: null, growth_rate: null,
    growth_frequency: null, growth_start_date: null, is_archived: false, position: 0,
    current_value: currentValue, current_value_primary: null, gain_loss: null, gain_loss_primary: null,
    value_count: 0, source: 'manual', connection_id: null, isin: null, maturity_date: null,
    group_id: null, ticker: null, ticker_exchange: null, last_price: null, last_price_at: null,
    logo_url: null, provider_value_date: null, average_price: null, total_invested: null,
    realized_gain: null, transaction_count: 0,
    ...over,
  }
}

// A synced CDB close to its maturity and a Treasury bond further out (ADR F0015).
const CDB = holding('cdb', 'CDB - BANCO C6 S.A.', 16399.4, {
  type: 'investment', connection_id: 'c1', source: 'pluggy', maturity_date: '2027-01-12',
  fixed_income_terms: {
    index: 'cdi', percent: 113, spread: null, grace_period_date: '2027-01-10',
    issuer: 'BANCO C6 S.A.', tax_exempt: false,
  },
})
const TREASURY = holding('ntnb', 'Tesouro IPCA+ 2032', 14506.85, {
  type: 'investment', maturity_date: '2032-08-15',
  fixed_income_terms: {
    index: 'ipca', percent: null, spread: 7.9, grace_period_date: null, issuer: null, tax_exempt: null,
  },
})
const HOUSE = holding('house', 'Casa', 300000, { type: 'real_estate' })
// Two debentures named after the broker that sold them (ADR F0016).
const INTER = 'INTER DISTRIBUIDORA DE TITULOS E VALORES MOBILIARIOS LTDA'
const debenture = (id: string, name: string, code: string, debtor: string | null) => holding(id, name, 5000, {
  type: 'investment', connection_id: 'c1', source: 'pluggy', entered_debtor: debtor,
  fixed_income_terms: {
    index: 'ipca', percent: null, spread: 6.9, grace_period_date: null, issuer: null, tax_exempt: true,
    subtype: 'debentures', code, debtor, distributor: INTER,
  },
})
const CMIN = debenture('cmin', 'DEBENTURES - INTER (1)', 'CMIN22', 'CSN Mineração')
const STBP = debenture('stbp', 'DEBENTURES - INTER (2)', 'STBP45', null)

beforeEach(() => {
  vi.clearAllMocks()
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(new Date('2026-12-17T12:00:00Z'))
  localStorage.clear()
  api.assets.list.mockResolvedValue([CDB, TREASURY, HOUSE, CMIN, STBP])
  api.assets.archivedCount.mockResolvedValue({ count: 0, by_wallet: {}, ungrouped: 0 })
  api.assets.portfolioTrend.mockResolvedValue({ assets: [], trend: [], total: 0 })
  api.assets.values.mockResolvedValue([])
  api.assets.valueTrend.mockResolvedValue([])
  api.assetGroups.list.mockResolvedValue([])
  api.currencies.list.mockResolvedValue([])
  api.fxRates.status.mockResolvedValue({ configured: false })
})

afterEach(() => {
  vi.useRealTimers()
})

const row = async (name: string) => (await screen.findByText(name)).closest('.grid') as HTMLElement

describe('Fixed income on the Assets page', () => {
  it('puts the rate and the maturity on the holding line, calling out one that is close', async () => {
    renderWithProviders(<AssetsPage />)

    const cdb = await row('CDB - BANCO C6 S.A.')
    expect(within(cdb).getByText('113% CDI')).toBeVisible()
    const soon = within(cdb).getByText(t('assets.maturesInDays', { count: 26 }))
    expect(soon).toHaveClass('text-amber-700')

    const treasury = await row('Tesouro IPCA+ 2032')
    expect(within(treasury).getByText('IPCA + 7.9%')).toBeVisible()
    const later = within(treasury).getByText(t('assets.maturesOnDate', { date: '8/15/2032' }))
    expect(later).not.toHaveClass('text-amber-700')

    const house = await row('Casa')
    expect(within(house).queryByText(/CDI|IPCA|matures/)).not.toBeInTheDocument()
  })

  it('lists the terms in the detail panel', async () => {
    const { user } = renderWithProviders(<AssetsPage />)
    await user.click(await screen.findByText('CDB - BANCO C6 S.A.'))

    const terms = await screen.findByRole('region', { name: t('assets.fixedIncomeTerms') })
    for (const [label, value] of [
      [t('assets.maturityDate'), '1/12/2027'],
      [t('assets.termsRate'), '113% CDI'],
      [t('assets.termsGrace'), '1/10/2027'],
      [t('assets.termsIssuer'), 'BANCO C6 S.A.'],
      [t('assets.termsTax'), t('assets.taxable')],
    ]) {
      expect(within(terms).getByText(label).nextElementSibling).toHaveTextContent(value)
    }
  })

  it('tells credit bonds apart by their debtor, or their code when none was typed', async () => {
    renderWithProviders(<AssetsPage />)
    expect(within(await row('DEBENTURES - INTER (1)')).getByText('CSN Mineração')).toBeVisible()
    expect(within(await row('DEBENTURES - INTER (2)')).getByText('STBP45')).toBeVisible()
    expect(within(await row('CDB - BANCO C6 S.A.')).queryByText('BANCO C6 S.A.')).not.toBeInTheDocument()
  })

  it("names a credit bond's bank its distributor, not its issuer", async () => {
    const { user } = renderWithProviders(<AssetsPage />)
    await user.click(await screen.findByText('DEBENTURES - INTER (1)'))

    const terms = await screen.findByRole('region', { name: t('assets.fixedIncomeTerms') })
    for (const [label, value] of [
      [t('assets.termsDebtor'), 'CSN Mineração'],
      [t('assets.termsCode'), 'CMIN22'],
      [t('assets.termsDistributor'), INTER],
    ]) {
      expect(within(terms).getByText(label).nextElementSibling).toHaveTextContent(value)
    }
    expect(within(terms).queryByText(t('assets.termsIssuer'))).not.toBeInTheDocument()
  })
})
