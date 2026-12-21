/**
 * Editing an entry from an expanded holding's ledger.
 *
 * The ledger under a holding offered only removing an entry; changing one (its
 * unit price, which drives the average price) meant going to the Transactions
 * tab. The ledger now opens the same holding dialog on that entry, which saves
 * it in place instead of recording a new one.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'

import { AddHoldingTransactionDialog, HoldingLedger } from '@/pages/assets'
import { renderWithProviders, t } from '@/test/utils'
import type { Asset, AssetTransaction } from '@/types'
import { formatAmountInput } from '@/lib/format'

const api = vi.hoisted(() => ({
  assets: {
    transactions: vi.fn(),
    addTransaction: vi.fn(),
    updateTransaction: vi.fn(),
    deleteTransaction: vi.fn(),
  },
}))

vi.mock('@/lib/api', () => ({ assets: api.assets }))

vi.mock('@/hooks/use-display-locale', () => ({
  useDisplayLocale: () => 'en-US',
  useDateLocale: () => 'en-US',
  useDisplayLocaleSettled: () => true,
}))
vi.mock('@/hooks/use-timezone', () => ({ useEffectiveTimezone: () => 'UTC' }))

function makeHolding(overrides: Partial<Asset> = {}): Asset {
  return {
    id: 'asset-1',
    user_id: 'user-1',
    name: 'Apple Inc.',
    type: 'stock',
    currency: 'USD',
    units: 10,
    valuation_method: 'market_price',
    purchase_date: '2026-01-15',
    purchase_price: 200,
    sell_date: null,
    is_sold: false,
    sell_price: null,
    growth_type: null,
    growth_rate: null,
    growth_frequency: null,
    growth_start_date: null,
    is_archived: false,
    position: 0,
    current_value: 250,
    current_value_primary: 250,
    gain_loss: 50,
    gain_loss_primary: 50,
    value_count: 1,
    source: 'manual',
    connection_id: null,
    isin: null,
    maturity_date: null,
    group_id: null,
    ticker: 'AAPL',
    ticker_exchange: null,
    last_price: 25,
    last_price_at: null,
    logo_url: null,
    provider_value_date: null,
    average_price: 20,
    total_invested: 200,
    realized_gain: 0,
    transaction_count: 1,
    ...overrides,
  }
}

function makeTransaction(overrides: Partial<AssetTransaction> = {}): AssetTransaction {
  return {
    id: 'tx-1',
    asset_id: 'asset-1',
    kind: 'buy',
    quantity: 10,
    price: 20,
    fee: 1.5,
    date: '2026-01-15',
    source: 'manual',
    notes: null,
    old_units: null,
    new_units: null,
    asset_name: 'Apple Inc.',
    ticker: 'AAPL',
    currency: 'USD',
    logo_url: null,
    ...overrides,
  }
}

function renderLedger(onEdit = vi.fn(), holding = makeHolding()) {
  renderWithProviders(
    <HoldingLedger
      asset={holding}
      locale="en-US"
      dateLocale="en-US"
      mask={(value) => value}
      canWrite
      onAdd={vi.fn()}
      onEdit={onEdit}
      onChanged={vi.fn()}
    />,
  )
  return onEdit
}

beforeEach(() => {
  vi.clearAllMocks()
  api.assets.updateTransaction.mockResolvedValue(makeHolding())
})

describe('HoldingLedger', () => {
  it('opens an entry for editing', async () => {
    const entry = makeTransaction()
    api.assets.transactions.mockResolvedValue([entry])
    const onEdit = renderLedger()

    const edit = await screen.findByRole('button', { name: t('assets.editTransaction') })
    edit.click()

    expect(onEdit).toHaveBeenCalledExactlyOnceWith(entry)
    // Removing stays next to it.
    expect(screen.getByRole('button', { name: t('common.delete') })).toBeInTheDocument()
  })

  // A holding whose connection is gone lets its trades be edited (the split test covers that).
  it('offers no editing on an entry a connection brought in', async () => {
    api.assets.transactions.mockResolvedValue([makeTransaction({ source: 'sync' })])
    renderLedger(vi.fn(), makeHolding({ connection_id: 'conn-1' }))

    await screen.findByText(t('assets.txBuy'))
    expect(screen.queryByRole('button', { name: t('assets.editTransaction') })).not.toBeInTheDocument()
  })
})

describe('AddHoldingTransactionDialog editing an entry', () => {
  function renderEdit(entry: AssetTransaction) {
    return renderWithProviders(
      <AddHoldingTransactionDialog
        assetId="asset-1"
        holding={makeHolding()}
        editingTx={entry}
        locale="en-US"
        onClose={vi.fn()}
        onChanged={vi.fn()}
      />,
    )
  }

  it('starts from the entry and saves it in place', async () => {
    const { user } = renderEdit(makeTransaction())

    expect(screen.getByText(new RegExp(t('assets.editTransaction')))).toBeInTheDocument()
    // The fields are text in the display format, as the Transactions tab's are.
    const quantity = screen.getByLabelText(t('assets.quantity'))
    const price = screen.getByLabelText(t('assets.unitPrice'))
    const fee = screen.getByLabelText(t('assets.fee'))
    expect(quantity).toHaveValue(formatAmountInput(10, 'en-US', 8))
    expect(price).toHaveValue(formatAmountInput(20, 'en-US', 6))
    expect(fee).toHaveValue(formatAmountInput(1.5, 'en-US', 2))

    await user.clear(price)
    await user.type(price, '18.5')
    await user.click(screen.getByRole('button', { name: t('common.save') }))

    await waitFor(() =>
      expect(api.assets.updateTransaction).toHaveBeenCalledExactlyOnceWith('tx-1', {
        kind: 'buy',
        quantity: 10,
        price: 18.5,
        fee: 1.5,
        date: '2026-01-15',
      }),
    )
    expect(api.assets.addTransaction).not.toHaveBeenCalled()
  })

  // The fields are written and read in the display format: a comma decimal
  // in pt-BR is the decimal, not a cut-off (parseFloat read "18,5" as 18).
  it('reads an edit in the display format of a pt-BR reader', async () => {
    const { user } = renderWithProviders(
      <AddHoldingTransactionDialog
        assetId="asset-1"
        holding={makeHolding()}
        editingTx={makeTransaction()}
        locale="pt-BR"
        onClose={vi.fn()}
        onChanged={vi.fn()}
      />,
    )

    const price = screen.getByLabelText(t('assets.unitPrice'))
    expect(price).toHaveValue(formatAmountInput(20, 'pt-BR', 6))
    await user.clear(price)
    await user.type(price, '18,5')
    await user.click(screen.getByRole('button', { name: t('common.save') }))

    await waitFor(() =>
      expect(api.assets.updateTransaction).toHaveBeenCalledExactlyOnceWith('tx-1', {
        kind: 'buy',
        quantity: 10,
        price: 18.5,
        fee: 1.5,
        date: '2026-01-15',
      }),
    )
  })

  it('does not warn of overselling when editing a sell of every held unit', () => {
    // The held units already leave this sell out, so the new-sell check does not fit.
    renderEdit(makeTransaction({ kind: 'sell', quantity: 15 }))

    expect(screen.queryByText(/only hold/i)).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: t('common.save') })).toBeEnabled()
  })

  it('keeps a trade a trade: no split on an edit', () => {
    renderEdit(makeTransaction())

    expect(screen.getByRole('button', { name: t('assets.txBuy') })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: t('assets.txSplit') })).not.toBeInTheDocument()
  })
})
