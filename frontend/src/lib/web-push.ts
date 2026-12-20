/**
 * Web Push on this device (ADR F0018): what the browser allows, and turning it
 * on or off. The server sends and writes the words; the service worker shows
 * them (public/push-sw.js).
 */
import { isAxiosError } from 'axios'

import { api } from '@/lib/api'

export interface PushDevice {
  id: string
  endpoint: string
  user_agent: string | null
  created_at: string
  last_sent_at: string | null
}

/** Where this device stands. */
export type PushState =
  /** The browser has no Web Push. */
  | 'unsupported'
  /** An iPhone or iPad in Safari: push only works from the Home Screen app. */
  | 'install'
  /** The person blocked notifications for the app. */
  | 'denied'
  | 'off'
  | 'on'

export interface PushEnvironment {
  hasPush: boolean
  standalone: boolean
  appleMobile: boolean
  permission: NotificationPermission | 'unsupported'
}

/** What decides the state, read from the browser. */
export function readEnvironment(win: Window = window): PushEnvironment {
  const nav = win.navigator as Navigator & { standalone?: boolean }
  const hasPush = 'serviceWorker' in nav && 'PushManager' in win && 'Notification' in win
  const standalone = nav.standalone === true || win.matchMedia?.('(display-mode: standalone)').matches === true
  // iPadOS says it is a Mac; a Mac has no touch screen.
  const appleMobile = /iPad|iPhone|iPod/.test(nav.userAgent) || (nav.platform === 'MacIntel' && nav.maxTouchPoints > 1)
  const notifications = (win as Window & { Notification?: typeof Notification }).Notification
  const permission = notifications ? notifications.permission : 'unsupported'
  return { hasPush, standalone, appleMobile, permission }
}

export function pushState(env: PushEnvironment, subscribed: boolean): PushState {
  if (env.appleMobile && !env.standalone) return 'install'
  if (!env.hasPush) return 'unsupported'
  if (env.permission === 'denied') return 'denied'
  return subscribed ? 'on' : 'off'
}

/** The server key as the browser wants it. */
export function keyBytes(base64url: string): Uint8Array<ArrayBuffer> {
  const padded = base64url.replace(/-/g, '+').replace(/_/g, '/') + '='.repeat((4 - (base64url.length % 4)) % 4)
  const binary = atob(padded)
  const bytes = new Uint8Array(new ArrayBuffer(binary.length))
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i)
  return bytes
}

export const pushApi = {
  /** The instance's key, or null when the instance has push off (the route is not there). */
  key: async (): Promise<string | null> => {
    try {
      const { data } = await api.get<{ public_key: string }>('/push/key')
      return data.public_key
    } catch (error) {
      if (isAxiosError(error) && error.response?.status === 404) return null
      throw error
    }
  },
  devices: async (): Promise<PushDevice[]> => (await api.get<PushDevice[]>('/push/devices')).data,
  add: async (subscription: PushSubscriptionJSON, locale: string): Promise<PushDevice> =>
    (await api.post<PushDevice>('/push/devices', { ...subscription, locale })).data,
  remove: async (id: string): Promise<void> => {
    await api.delete(`/push/devices/${id}`)
  },
  test: async (): Promise<number> => (await api.post<{ sent: number }>('/push/test')).data.sent,
}

async function registration(): Promise<ServiceWorkerRegistration> {
  return navigator.serviceWorker.ready
}

/** This device's subscription, if push is on for it. */
export async function currentSubscription(): Promise<PushSubscription | null> {
  if (!readEnvironment().hasPush) return null
  return (await registration()).pushManager.getSubscription()
}

/** Ask for permission. Call it in the tap's own handler: Safari asks only then. */
export function askPermission(): Promise<NotificationPermission> {
  return Notification.requestPermission()
}

/** Once the person answered, subscribe the device and tell the server. */
export async function enablePush(
  publicKey: string,
  locale: string,
  asked: Promise<NotificationPermission>,
): Promise<PushState> {
  const permission = await asked
  if (permission !== 'granted') return permission === 'denied' ? 'denied' : 'off'
  const manager = (await registration()).pushManager
  const subscription =
    (await manager.getSubscription()) ??
    (await manager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(publicKey) }))
  await pushApi.add(subscription.toJSON(), locale)
  return 'on'
}

/** Stop push on this device, on the server and in the browser. */
export async function disablePush(devices: PushDevice[]): Promise<void> {
  const subscription = await currentSubscription()
  if (!subscription) return
  const mine = devices.find((device) => device.endpoint === subscription.endpoint)
  if (mine) await pushApi.remove(mine.id)
  await subscription.unsubscribe()
}
