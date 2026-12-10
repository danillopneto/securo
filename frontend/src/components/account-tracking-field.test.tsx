import { fireEvent, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { renderWithProviders } from '@/test/utils'
import type { Account } from '@/types'

import { AccountTrackingField } from './account-tracking-field'

const accountsApi = vi.hoisted(() => ({
  setViewPreference: vi.fn(),
}))
vi.mock('@/lib/api', () => ({ accounts: accountsApi }))

function account(overrides: Partial<Account> = {}): Account {
  return { id: 'acc-1', name: 'Hers', type: 'checking', ...overrides } as Account
}

beforeEach(() => {
  vi.clearAllMocks()
})

describe('AccountTrackingField', () => {
  it('marks the account as only tracked for the person', async () => {
    accountsApi.setViewPreference.mockResolvedValue({ account_id: 'acc-1', mode: 'tracking_only', tracking_only: true })
    renderWithProviders(<AccountTrackingField account={account()} />)

    const toggle = screen.getByRole('switch', { name: 'Only track' })
    expect(toggle).toHaveAttribute('aria-checked', 'false')
    fireEvent.click(toggle)

    await waitFor(() => expect(accountsApi.setViewPreference).toHaveBeenCalledWith('acc-1', 'tracking_only'))
    await waitFor(() => expect(toggle).toHaveAttribute('aria-checked', 'true'))
  })

  it('counts it again when switched off', async () => {
    accountsApi.setViewPreference.mockResolvedValue({ account_id: 'acc-1', mode: null, tracking_only: false })
    renderWithProviders(<AccountTrackingField account={account({ tracking_only: true })} />)

    const toggle = screen.getByRole('switch', { name: 'Only track' })
    expect(toggle).toHaveAttribute('aria-checked', 'true')
    fireEvent.click(toggle)

    await waitFor(() => expect(accountsApi.setViewPreference).toHaveBeenCalledWith('acc-1', null))
    await waitFor(() => expect(toggle).toHaveAttribute('aria-checked', 'false'))
  })

  it('says so when the change fails, and keeps the switch as it was', async () => {
    accountsApi.setViewPreference.mockRejectedValue(new Error('500'))
    renderWithProviders(<AccountTrackingField account={account()} />)

    const toggle = screen.getByRole('switch', { name: 'Only track' })
    fireEvent.click(toggle)

    expect(await screen.findByRole('alert')).toHaveTextContent('Could not change how you see this account. Try again.')
    expect(toggle).toHaveAttribute('aria-checked', 'false')
  })
})
