import { screen, waitFor } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'

import { NotificationPreferences } from '@/components/notification-preferences'
import { renderWithProviders, t } from '@/test/utils'

vi.mock('@/contexts/workspace-context', () => ({
  useWorkspace: () => ({ current: { id: 'ws-1', name: 'Home' } }),
}))

const api = vi.hoisted(() => ({ preferences: vi.fn(), setPreference: vi.fn() }))
vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  notifications: api,
}))

const push = vi.hoisted(() => ({
  key: vi.fn(),
  devices: vi.fn(),
  test: vi.fn(),
  environment: vi.fn(),
  subscription: vi.fn(),
  enable: vi.fn(),
  disable: vi.fn(),
  ask: vi.fn(),
}))
vi.mock('@/lib/web-push', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/web-push')>()),
  pushApi: { key: push.key, devices: push.devices, test: push.test, add: vi.fn(), remove: vi.fn() },
  readEnvironment: push.environment,
  currentSubscription: push.subscription,
  enablePush: push.enable,
  askPermission: push.ask,
  disablePush: push.disable,
}))

const ENDPOINT = 'https://web.push.apple.com/device'
const desktop = { hasPush: true, standalone: true, appleMobile: false, permission: 'default' }

beforeEach(() => {
  vi.clearAllMocks()
  api.preferences.mockResolvedValue([{ kind: 'budget_threshold', channels: { in_app: true } }])
  push.key.mockResolvedValue('BKEY')
  push.devices.mockResolvedValue([])
  push.subscription.mockResolvedValue(null)
  push.environment.mockReturnValue(desktop)
})

it('shows nothing about the phone where the instance has push off', async () => {
  push.key.mockResolvedValue(null)
  renderWithProviders(<NotificationPreferences />)
  await screen.findByRole('switch')
  expect(screen.queryByText(t('notifications.push.title'))).not.toBeInTheDocument()
})

it('turns push on for this device from a tap', async () => {
  const asked = Promise.resolve('granted')
  push.ask.mockReturnValue(asked)
  push.enable.mockResolvedValue('on')
  const { user } = renderWithProviders(<NotificationPreferences />)
  await user.click(await screen.findByRole('button', { name: t('notifications.push.enable') }))
  // Asked in the tap itself, as Safari requires; the rest follows the answer.
  expect(push.ask).toHaveBeenCalledTimes(1)
  await waitFor(() => expect(push.enable).toHaveBeenCalledWith('BKEY', expect.any(String), asked))
})

it('tells an iPhone in Safari to open the Home Screen app', async () => {
  push.environment.mockReturnValue({ ...desktop, appleMobile: true, standalone: false })
  renderWithProviders(<NotificationPreferences />)
  expect(await screen.findByText(t('notifications.push.install'))).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: t('notifications.push.enable') })).not.toBeInTheDocument()
})

it('offers a test and turning it off once the device is on', async () => {
  push.subscription.mockResolvedValue({ endpoint: ENDPOINT })
  push.devices.mockResolvedValue([{ id: 'd1', endpoint: ENDPOINT, user_agent: null, created_at: '', last_sent_at: null }])
  push.environment.mockReturnValue({ ...desktop, permission: 'granted' })
  push.test.mockResolvedValue(1)
  const { user } = renderWithProviders(<NotificationPreferences />)
  expect(await screen.findByText(t('notifications.push.enabled'))).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: t('notifications.push.test') }))
  await waitFor(() => expect(push.test).toHaveBeenCalled())
  expect(screen.getByRole('button', { name: t('notifications.push.disable') })).toBeInTheDocument()
})

it('gives each kind a phone switch beside the app one once a device is on', async () => {
  api.preferences.mockResolvedValue([{ kind: 'budget_threshold', channels: { in_app: true, web_push: false } }])
  api.setPreference.mockResolvedValue(undefined)
  const { user } = renderWithProviders(<NotificationPreferences />)
  const kind = t('notifications.kind.budget_threshold.label')
  const phone = await screen.findByRole('switch', {
    name: t('notifications.push.switchLabel', { kind, channel: t('notifications.push.channelPhone') }),
  })
  const app = screen.getByRole('switch', {
    name: t('notifications.push.switchLabel', { kind, channel: t('notifications.push.channelApp') }),
  })
  expect(app).toBeChecked()
  expect(phone).not.toBeChecked()
  await user.click(phone)
  await waitFor(() =>
    expect(api.setPreference).toHaveBeenCalledWith(
      expect.objectContaining({ kind: 'budget_threshold', channel: 'web_push', enabled: true }),
      expect.anything(),
    ),
  )
})
