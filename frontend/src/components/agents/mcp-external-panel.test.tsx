import { fireEvent, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { renderWithProviders } from '@/test/utils'

const api = vi.hoisted(() => ({ info: vi.fn(), create: vi.fn(), changeTools: vi.fn() }))
vi.mock('@/lib/api', () => ({ agents: { info: api.info, mcpTokens: { create: api.create, changeTools: api.changeTools } } }))
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))

import { McpExternalPanel } from './mcp-external-panel'

describe('McpExternalPanel', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    api.info.mockResolvedValue({ external_mcp_url: 'https://money.example/mcp', mcp_external_ttl_days: 90 })
    api.changeTools.mockResolvedValue(['propose_create_rule', 'propose_categorize', 'propose_something_new'])
    api.create.mockResolvedValue({ token: 'tok', expires_in_seconds: 1, expires_in_days: 90, read_only: true })
  })

  it('creates a token that only reads by default, for the configured address', async () => {
    renderWithProviders(<McpExternalPanel />)
    expect(await screen.findByRole('switch', { name: 'Allow changes' })).toHaveAttribute('aria-checked', 'false')
    fireEvent.click(screen.getByRole('button', { name: 'Generate token' }))
    await waitFor(() => expect(api.create).toHaveBeenCalledWith({ read_only: true }))
    expect(await screen.findByText('https://money.example/mcp')).toBeInTheDocument()
  })

  it('creates a token with only the changes that were checked', async () => {
    renderWithProviders(<McpExternalPanel />)
    fireEvent.click(await screen.findByRole('switch', { name: 'Allow changes' }))
    // Nothing is checked at first, and a token that changes nothing is a read-only one.
    expect(await screen.findByRole('checkbox', { name: 'Create rule' })).not.toBeChecked()
    expect(screen.getByRole('checkbox', { name: 'propose_something_new' })).not.toBeChecked()
    expect(screen.getByRole('button', { name: 'Generate token' })).toBeDisabled()
    fireEvent.click(screen.getByRole('checkbox', { name: 'Re-categorize transactions' }))
    fireEvent.click(screen.getByRole('button', { name: 'Generate token' }))
    await waitFor(() => expect(api.create).toHaveBeenCalledWith({ read_only: false, change_tools: ['propose_categorize'] }))
  })

  it('checks and unchecks all of them', async () => {
    renderWithProviders(<McpExternalPanel />)
    fireEvent.click(await screen.findByRole('switch', { name: 'Allow changes' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Check all' }))
    expect(screen.getAllByRole('checkbox', { checked: true })).toHaveLength(3)
    fireEvent.click(screen.getByRole('button', { name: 'Uncheck all' }))
    expect(screen.queryAllByRole('checkbox', { checked: true })).toHaveLength(0)
  })

  it('says when the list could not be loaded', async () => {
    api.changeTools.mockRejectedValue(new Error('down'))
    renderWithProviders(<McpExternalPanel />)
    fireEvent.click(await screen.findByRole('switch', { name: 'Allow changes' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not load the list of changes.')
    expect(screen.getByRole('button', { name: 'Generate token' })).toBeDisabled()
  })
})
