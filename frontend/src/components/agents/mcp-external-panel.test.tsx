import { fireEvent, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { renderWithProviders } from '@/test/utils'

const api = vi.hoisted(() => ({ info: vi.fn(), create: vi.fn() }))
vi.mock('@/lib/api', () => ({ agents: { info: api.info, mcpTokens: { create: api.create } } }))
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))

import { McpExternalPanel } from './mcp-external-panel'

describe('McpExternalPanel', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    api.info.mockResolvedValue({ external_mcp_url: 'https://money.example/mcp', mcp_external_ttl_days: 90 })
    api.create.mockResolvedValue({ token: 'tok', expires_in_seconds: 1, expires_in_days: 90, read_only: true })
  })

  it('creates a token that only reads by default, for the configured address', async () => {
    renderWithProviders(<McpExternalPanel />)
    expect(await screen.findByRole('switch', { name: 'Allow changes' })).toHaveAttribute('aria-checked', 'false')
    fireEvent.click(screen.getByRole('button', { name: 'Generate token' }))
    await waitFor(() => expect(api.create).toHaveBeenCalledWith({ read_only: true }))
    expect(await screen.findByText('https://money.example/mcp')).toBeInTheDocument()
  })

  it('creates a token that can change data when asked', async () => {
    renderWithProviders(<McpExternalPanel />)
    fireEvent.click(await screen.findByRole('switch', { name: 'Allow changes' }))
    fireEvent.click(screen.getByRole('button', { name: 'Generate token' }))
    await waitFor(() => expect(api.create).toHaveBeenCalledWith({ read_only: false }))
  })
})
