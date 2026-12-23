import { beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'

import { SyncedHoldingDialog } from '@/components/synced-holding-dialog'
import { canEnterAveragePrice, syncedTypeOptions } from '@/lib/asset-types'
import { renderWithProviders, t } from '@/test/utils'
import type { Asset } from '@/types'

const { api, display } = vi.hoisted(() => ({ api: { assets: { update: vi.fn() } }, display: { settled: true } }))
vi.mock('@/lib/api', () => api)
vi.mock('@/hooks/use-display-locale', () => ({
  useDisplayLocale: () => 'pt-BR',
  useDateLocale: () => 'pt-BR',
  useDisplayLocaleSettled: () => display.settled,
}))
vi.mock('@/hooks/use-privacy-mode', () => ({ usePrivacyMode: () => ({ mask: (value: string) => value }) }))

const SUZB3 = {
  id: 'suzb', name: 'SUZANO', ticker: 'SUZB3.SA', type: 'stock', currency: 'BRL', units: 400,
  valuation_method: 'market_price', connection_id: 'c1', source: 'pluggy', is_sold: false,
  average_price: null, transaction_count: 0,
} as unknown as Asset

const priceField = () => screen.getByRole('textbox')
const save = () => screen.getByRole('button', { name: t('common.save') })

beforeEach(() => {
  vi.clearAllMocks()
  api.assets.update.mockResolvedValue(SUZB3)
})

describe('Synced holding dialog', () => {
  it('saves the average price, showing the total it adds up to', async () => {
    const onClose = vi.fn()
    const { user } = renderWithProviders(<SyncedHoldingDialog asset={SUZB3} onClose={onClose} />)
    expect(save()).toBeDisabled()

    await user.type(priceField(), '50,38')
    expect(priceField()).toHaveAccessibleDescription(/20\.152,00/)
    await user.click(save())

    await waitFor(() => expect(onClose).toHaveBeenCalled())
    // The type was not touched, so it is not sent.
    expect(api.assets.update).toHaveBeenCalledWith('suzb', { entered_average_price: 50.38 })
  })

  it('refuses a price of zero and takes one back when emptied', async () => {
    const entered = { ...SUZB3, average_price: 50.38, average_price_entered: true }
    const { user } = renderWithProviders(<SyncedHoldingDialog asset={entered} onClose={vi.fn()} />)
    expect(priceField()).toHaveValue('50,38')

    await user.clear(priceField())
    await user.type(priceField(), '0')
    expect(priceField()).toHaveAccessibleDescription(t('assets.avgPriceInvalid'))
    expect(save()).toBeDisabled()

    await user.clear(priceField())
    await user.click(save())
    expect(api.assets.update).toHaveBeenCalledWith('suzb', { entered_average_price: null })
  })

  it('refuses a price with more decimals than a price keeps, rather than rounding it', async () => {
    const { user } = renderWithProviders(<SyncedHoldingDialog asset={SUZB3} onClose={vi.fn()} />)

    await user.clear(priceField())
    await user.type(priceField(), '50,1234567')
    expect(priceField()).toHaveAccessibleDescription(t('assets.avgPriceInvalid'))
    expect(save()).toBeDisabled()

    await user.clear(priceField())
    await user.type(priceField(), '50,123456')
    expect(priceField()).not.toHaveAttribute('aria-invalid')
  })

  // The price is written in the number format when the form opens: written
  // before the format loads, it would be read later in another one.
  it('waits for the number format before writing the price', () => {
    display.settled = false
    try {
      renderWithProviders(<SyncedHoldingDialog asset={SUZB3} onClose={vi.fn()} />)
      expect(screen.getByRole('status')).toHaveTextContent(t('common.loading'))
      expect(screen.queryByRole('textbox')).not.toBeInTheDocument()
    } finally {
      display.settled = true
    }
  })

  it('saves only the type of a holding whose price comes from its trades', async () => {
    const ledger = { ...SUZB3, average_price: 42, transaction_count: 3 }
    const { user } = renderWithProviders(<SyncedHoldingDialog asset={ledger} onClose={vi.fn()} />)
    expect(priceField()).toBeDisabled()
    expect(priceField()).toHaveAccessibleDescription(t('assets.avgPriceFromTrades'))

    await user.click(screen.getByRole('combobox', { name: t('assets.type') }))
    await user.click(await screen.findByRole('option', { name: t('assets.typeReit') }))
    await user.click(save())

    expect(api.assets.update).toHaveBeenCalledWith('suzb', { type: 'reit' })
  })
})

describe('What can be edited', () => {
  it('asks for a price only where no purchase history can give one', () => {
    expect(canEnterAveragePrice(SUZB3)).toBe(true)
    expect(canEnterAveragePrice({ ...SUZB3, connection_id: null })).toBe(false)
    expect(canEnterAveragePrice({ ...SUZB3, valuation_method: 'manual' })).toBe(false)
    expect(canEnterAveragePrice({ ...SUZB3, is_sold: true })).toBe(false)
    expect(canEnterAveragePrice({ ...SUZB3, average_price: 42, transaction_count: 3 })).toBe(false)
  })

  it('leaves out the generic type where the next sync would replace it', () => {
    expect(syncedTypeOptions(SUZB3)).not.toContain('investment')
    expect(syncedTypeOptions({ type: 'investment', valuation_method: 'manual' })).toContain('investment')
  })

  it('lets a fixed-income holding take its maturity back, and keeps it off a stock', async () => {
    const bond = {
      ...SUZB3, id: 'cdb', name: 'CDB - BANCO C6 S.A.', ticker: null, type: 'investment',
      valuation_method: 'manual', units: null, maturity_date: '2027-03-04',
    } as unknown as Asset
    const onClose = vi.fn()
    const { user } = renderWithProviders(<SyncedHoldingDialog asset={bond} onClose={onClose} />)
    expect(screen.getByText(t('assets.maturitySyncNote'))).toBeInTheDocument()
    expect(save()).toBeDisabled()

    await user.click(screen.getByLabelText(t('assets.maturityDate')))
    await user.click(await screen.findByRole('button', { name: t('common.clearDate') }))
    await user.click(save())

    await waitFor(() => expect(onClose).toHaveBeenCalled())
    expect(api.assets.update).toHaveBeenCalledWith('cdb', { maturity_date: null })
  })

  it('offers no maturity on a market-priced holding', () => {
    renderWithProviders(<SyncedHoldingDialog asset={SUZB3} onClose={vi.fn()} />)
    expect(screen.queryByText(t('assets.maturityDate'))).not.toBeInTheDocument()
  })

  it("takes a credit bond's debtor, trimmed, and takes it back when emptied", async () => {
    const debenture = {
      ...SUZB3, id: 'cmin', name: 'DEBENTURES - INTER', ticker: null, type: 'investment',
      valuation_method: 'manual', units: null, entered_debtor: null,
      fixed_income_terms: { subtype: 'debentures', code: 'CMIN22', debtor: null },
    } as unknown as Asset
    const { user, unmount } = renderWithProviders(<SyncedHoldingDialog asset={debenture} onClose={vi.fn()} />)
    expect(screen.getByText(t('assets.debtorNote'))).toBeInTheDocument()

    await user.type(screen.getByLabelText(t('assets.termsDebtor')), '  CSN Mineração ')
    await user.click(save())
    await waitFor(() => expect(api.assets.update).toHaveBeenCalledWith('cmin', { entered_debtor: 'CSN Mineração' }))
    unmount()

    const typed = { ...debenture, entered_debtor: 'CSN Mineração' } as Asset
    renderWithProviders(<SyncedHoldingDialog asset={typed} onClose={vi.fn()} />)
    await user.clear(screen.getByLabelText(t('assets.termsDebtor')))
    await user.click(save())
    await waitFor(() => expect(api.assets.update).toHaveBeenLastCalledWith('cmin', { entered_debtor: null }))
  })

  it('asks no debtor of a bank bond', () => {
    const cdb = {
      ...SUZB3, id: 'cdb', type: 'investment', valuation_method: 'manual',
      fixed_income_terms: { subtype: 'cdb', issuer: 'BANCO C6 S.A.' },
    } as unknown as Asset
    renderWithProviders(<SyncedHoldingDialog asset={cdb} onClose={vi.fn()} />)
    expect(screen.queryByLabelText(t('assets.termsDebtor'))).not.toBeInTheDocument()
  })
})
