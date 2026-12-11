import { beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'
import { toast } from 'sonner'

import { providerCredentials, type MyProviderCredentialStatus } from '@/lib/api'
import { renderWithProviders } from '@/test/utils'

import { MyProviderCredentialsDialog } from './my-provider-credentials-dialog'

vi.mock('@/lib/api', () => ({
  providerCredentials: {
    mine: vi.fn(),
    set: vi.fn(),
    remove: vi.fn(),
  },
}))
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))

const notSet: MyProviderCredentialStatus = {
  name: 'pluggy',
  fields: ['pluggy_client_id', 'pluggy_client_secret'],
  has_credentials: false,
  invalid: false,
  connections: 0,
  can_store_secrets: true,
}

beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(providerCredentials.mine).mockResolvedValue([notSet])
  vi.mocked(providerCredentials.set).mockResolvedValue()
  vi.mocked(providerCredentials.remove).mockResolvedValue()
})

describe('My bank provider clients', () => {
  it('saves my own Pluggy client once both fields are filled', async () => {
    const { user } = renderWithProviders(<MyProviderCredentialsDialog open onClose={vi.fn()} />)

    expect(await screen.findByText("Not set: the workspace's client is used")).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Set client: Pluggy' }))
    const form = screen.getByRole('form', { name: 'Pluggy' })
    const [clientId, clientSecret] = Array.from(form.querySelectorAll('input'))
    const save = within(form).getByRole('button', { name: /save/i })

    expect(clientId).toHaveAttribute('type', 'password')
    await user.type(clientId, 'my-client')
    expect(save).toBeDisabled()
    await user.type(clientSecret, 'my-secret')
    await user.click(save)

    await waitFor(() =>
      expect(providerCredentials.set).toHaveBeenCalledWith('pluggy', {
        pluggy_client_id: 'my-client',
        pluggy_client_secret: 'my-secret',
      }),
    )
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith('Client saved'))
  })

  it('shows my own client and explains why it cannot move while I have connections', async () => {
    vi.mocked(providerCredentials.mine).mockResolvedValue([{ ...notSet, has_credentials: true, connections: 2 }])
    vi.mocked(providerCredentials.remove).mockRejectedValue({
      response: { status: 409, data: { detail: 'provider_account_change' } },
    })
    const { user } = renderWithProviders(<MyProviderCredentialsDialog open onClose={vi.fn()} />)

    expect(await screen.findByText('Your own client')).toBeInTheDocument()
    expect(screen.getByText('Your connections: 2')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Remove: Pluggy' }))
    await user.click(within(screen.getAllByRole('dialog').at(-1)!).getByRole('button', { name: 'Remove' }))

    await waitFor(() => expect(providerCredentials.remove).toHaveBeenCalledWith('pluggy'))
    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith('You have Pluggy connections under another client. Delete them first.'),
    )
  })

  it.each([
    ['provider_credentials_rejected', 400, 'Pluggy refused this Client ID and Secret. Copy them again from the Pluggy dashboard.'],
    ['provider_unreachable', 502, "Couldn't reach the bank provider to check these credentials. Nothing was saved; try again in a moment."],
  ])('explains a pair the server would not save (%s) and keeps the form open', async (detail, status, message) => {
    vi.mocked(providerCredentials.set).mockRejectedValue({ response: { status, data: { detail } } })
    const { user } = renderWithProviders(<MyProviderCredentialsDialog open onClose={vi.fn()} />)

    await user.click(await screen.findByRole('button', { name: 'Set client: Pluggy' }))
    const form = screen.getByRole('form', { name: 'Pluggy' })
    const [clientId, clientSecret] = Array.from(form.querySelectorAll('input'))
    await user.type(clientId, 'my-client')
    await user.type(clientSecret, 'wrong-secret')
    await user.click(within(form).getByRole('button', { name: /save/i }))

    await waitFor(() => expect(toast.error).toHaveBeenCalledWith(message))
    expect(toast.success).not.toHaveBeenCalled()
    // The values stay, so the person can fix the one they mistyped.
    expect(screen.getByRole('form', { name: 'Pluggy' })).toBeInTheDocument()
    expect(clientSecret).toHaveValue('wrong-secret')
  })

  it('cannot set a client while the instance cannot store secrets', async () => {
    vi.mocked(providerCredentials.mine).mockResolvedValue([{ ...notSet, can_store_secrets: false }])
    renderWithProviders(<MyProviderCredentialsDialog open onClose={vi.fn()} />)

    expect(await screen.findByRole('button', { name: 'Set client: Pluggy' })).toBeDisabled()
    expect(screen.getByText(/SECRET_KEY/)).toBeInTheDocument()
  })

  it('reads nothing while closed', () => {
    renderWithProviders(<MyProviderCredentialsDialog open={false} onClose={vi.fn()} />)
    expect(providerCredentials.mine).not.toHaveBeenCalled()
  })
})
