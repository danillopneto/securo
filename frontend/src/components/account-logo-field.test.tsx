import { screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { renderWithProviders } from '@/test/utils'
import type { Account } from '@/types'

import { AccountIcon } from './account-icon'
import { AccountLogoField } from './account-logo-field'

const accountsApi = vi.hoisted(() => ({
  uploadLogo: vi.fn(),
  removeLogo: vi.fn(),
  logo: vi.fn(),
}))
vi.mock('@/lib/api', () => ({ accounts: accountsApi }))

const PNG = new Blob([new Uint8Array([0x89, 0x50, 0x4e, 0x47])], { type: 'image/png' })

function account(overrides: Partial<Account> = {}): Account {
  return {
    id: 'acc-1',
    name: 'Checking',
    type: 'checking',
    institution_logo_url: null,
    logo_id: null,
    ...overrides,
  } as Account
}

function pngFile(size = 4) {
  return new File([new Uint8Array(size)], 'logo.png', { type: 'image/png' })
}

beforeEach(() => {
  vi.clearAllMocks()
  accountsApi.logo.mockResolvedValue(PNG)
})

describe('AccountIcon', () => {
  it('shows the uploaded logo instead of the institution logo', async () => {
    const { container } = renderWithProviders(
      <AccountIcon account={account({ logo_id: 'logo-1', institution_logo_url: 'https://bank.example/logo.png' })} />,
    )
    await waitFor(() => expect(container.querySelector('img')?.getAttribute('src')).toMatch(/^data:image\/png/))
    expect(accountsApi.logo).toHaveBeenCalledWith('acc-1')
  })

  it('keeps the institution logo when there is no uploaded one, without fetching', () => {
    const { container } = renderWithProviders(
      <AccountIcon account={account({ institution_logo_url: 'https://bank.example/logo.png' })} />,
    )
    expect(container.querySelector('img')?.getAttribute('src')).toBe('https://bank.example/logo.png')
    expect(accountsApi.logo).not.toHaveBeenCalled()
  })

  it('falls back to the institution logo when the uploaded one cannot be loaded', async () => {
    accountsApi.logo.mockRejectedValue(new Error('404'))
    const { container } = renderWithProviders(
      <AccountIcon account={account({ logo_id: 'gone', institution_logo_url: 'https://bank.example/logo.png' })} />,
    )
    await waitFor(() => expect(accountsApi.logo).toHaveBeenCalled())
    expect(container.querySelector('img')?.getAttribute('src')).toBe('https://bank.example/logo.png')
  })
})

describe('AccountLogoField', () => {
  it('uploads a picked file and offers to remove it afterwards', async () => {
    accountsApi.uploadLogo.mockResolvedValue(account({ logo_id: 'logo-new' }))
    const { user } = renderWithProviders(<AccountLogoField account={account()} />)

    expect(screen.getByRole('button', { name: 'Upload logo' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Remove logo' })).not.toBeInTheDocument()

    const file = pngFile()
    await user.upload(screen.getByTestId('account-logo-input'), file)

    await waitFor(() => expect(accountsApi.uploadLogo).toHaveBeenCalledWith('acc-1', file))
    expect(await screen.findByRole('button', { name: 'Replace logo' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Remove logo' })).toBeInTheDocument()
  })

  it('removes the logo', async () => {
    accountsApi.removeLogo.mockResolvedValue(account({ logo_id: null }))
    const { user } = renderWithProviders(<AccountLogoField account={account({ logo_id: 'logo-1' })} />)

    await user.click(screen.getByRole('button', { name: 'Remove logo' }))

    await waitFor(() => expect(accountsApi.removeLogo).toHaveBeenCalledWith('acc-1'))
    expect(await screen.findByRole('button', { name: 'Upload logo' })).toBeInTheDocument()
  })

  it('refuses a file over 5 MB without sending it', async () => {
    const { user } = renderWithProviders(<AccountLogoField account={account()} />)

    await user.upload(screen.getByTestId('account-logo-input'), pngFile(5 * 1024 * 1024 + 1))

    expect(await screen.findByRole('alert')).toHaveTextContent('That image could not be used.')
    expect(accountsApi.uploadLogo).not.toHaveBeenCalled()
  })

  it('says so when the server refuses the image', async () => {
    accountsApi.uploadLogo.mockRejectedValue({ response: { status: 400, data: { detail: 'nope' } } })
    const { user } = renderWithProviders(<AccountLogoField account={account()} />)

    await user.upload(screen.getByTestId('account-logo-input'), pngFile())

    expect(await screen.findByRole('alert')).toHaveTextContent('That image could not be used.')
    expect(screen.queryByRole('button', { name: 'Remove logo' })).not.toBeInTheDocument()
  })
})
