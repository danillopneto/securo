import { fireEvent, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { renderWithProviders, t } from '@/test/utils'
import type { Account } from '@/types'

import { AccountReservesInvestmentsField } from './account-reserves-investments-field'

const accountsApi = vi.hoisted(() => ({
  setReservesAsInvestments: vi.fn(),
}))
vi.mock('@/lib/api', () => ({ accounts: accountsApi }))

function account(overrides: Partial<Account> = {}): Account {
  return { id: 'acc-1', name: 'Mercado Pago', type: 'checking', connection_id: 'conn-1', ...overrides } as Account
}

const toggle = () => screen.getByRole('switch', { name: t('accounts.reservesAsInvestments') })

beforeEach(() => {
  vi.clearAllMocks()
})

describe('AccountReservesInvestmentsField', () => {
  it('counts the reserves as investments when switched on', async () => {
    accountsApi.setReservesAsInvestments.mockResolvedValue({ account_id: 'acc-1', reserves_as_investments: true })
    renderWithProviders(<AccountReservesInvestmentsField account={account()} canWrite />)

    expect(toggle()).toHaveAttribute('aria-checked', 'false')
    fireEvent.click(toggle())

    await waitFor(() => expect(accountsApi.setReservesAsInvestments).toHaveBeenCalledWith('acc-1', true))
    await waitFor(() => expect(toggle()).toHaveAttribute('aria-checked', 'true'))
  })

  it('stops counting them when switched off', async () => {
    accountsApi.setReservesAsInvestments.mockResolvedValue({ account_id: 'acc-1', reserves_as_investments: false })
    renderWithProviders(
      <AccountReservesInvestmentsField account={account({ reserves_as_investments: true })} canWrite />,
    )

    expect(toggle()).toHaveAttribute('aria-checked', 'true')
    fireEvent.click(toggle())

    await waitFor(() => expect(accountsApi.setReservesAsInvestments).toHaveBeenCalledWith('acc-1', false))
    await waitFor(() => expect(toggle()).toHaveAttribute('aria-checked', 'false'))
  })

  it('says so when the change fails, and keeps the switch as it was', async () => {
    accountsApi.setReservesAsInvestments.mockRejectedValue(new Error('500'))
    renderWithProviders(<AccountReservesInvestmentsField account={account()} canWrite />)

    fireEvent.click(toggle())

    expect(await screen.findByRole('alert')).toHaveTextContent(t('accounts.reservesAsInvestmentsFailed'))
    expect(toggle()).toHaveAttribute('aria-checked', 'false')
  })

  it('shows a viewer the setting without letting them change it', () => {
    renderWithProviders(
      <AccountReservesInvestmentsField account={account({ reserves_as_investments: true })} canWrite={false} />,
    )

    expect(toggle()).toHaveAttribute('aria-checked', 'true')
    expect(toggle()).toBeDisabled()
  })
})
