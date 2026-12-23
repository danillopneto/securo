import { describe, expect, it } from 'vitest'

import { keyBytes, pushState, readEnvironment, type PushEnvironment } from './web-push'

const desktop: PushEnvironment = { hasPush: true, standalone: false, appleMobile: false, permission: 'default' }

describe('pushState', () => {
  it('asks an iPhone in Safari to open the Home Screen app first', () => {
    expect(pushState({ ...desktop, appleMobile: true, hasPush: false }, false)).toBe('install')
  })

  it('lets the Home Screen app on an iPhone turn push on', () => {
    expect(pushState({ ...desktop, appleMobile: true, standalone: true }, false)).toBe('off')
  })

  it('says when the browser has no push, or the person blocked it', () => {
    expect(pushState({ ...desktop, hasPush: false }, false)).toBe('unsupported')
    expect(pushState({ ...desktop, permission: 'denied' }, false)).toBe('denied')
  })

  it('is on only when this device is subscribed and known to the server', () => {
    expect(pushState({ ...desktop, permission: 'granted' }, true)).toBe('on')
    expect(pushState({ ...desktop, permission: 'granted' }, false)).toBe('off')
  })
})

describe('readEnvironment', () => {
  const fakeWindow = (overrides: {
    userAgent?: string
    platform?: string
    maxTouchPoints?: number
    standalone?: boolean
    displayStandalone?: boolean
    push?: boolean
  }) =>
    ({
      navigator: {
        userAgent: overrides.userAgent ?? 'Mozilla/5.0 (Windows NT 10.0)',
        platform: overrides.platform ?? 'Win32',
        maxTouchPoints: overrides.maxTouchPoints ?? 0,
        standalone: overrides.standalone,
        ...(overrides.push ? { serviceWorker: {} } : {}),
      },
      ...(overrides.push ? { PushManager: class {}, Notification: { permission: 'default' } } : {}),
      matchMedia: () => ({ matches: overrides.displayStandalone ?? false }),
    }) as unknown as Window

  it('knows an iPhone, and an iPad that calls itself a Mac', () => {
    expect(readEnvironment(fakeWindow({ userAgent: 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0)' })).appleMobile).toBe(true)
    expect(readEnvironment(fakeWindow({ platform: 'MacIntel', maxTouchPoints: 5 })).appleMobile).toBe(true)
    expect(readEnvironment(fakeWindow({ platform: 'MacIntel' })).appleMobile).toBe(false)
  })

  it('knows the installed app by either of the signals browsers give', () => {
    expect(readEnvironment(fakeWindow({ standalone: true })).standalone).toBe(true)
    expect(readEnvironment(fakeWindow({ displayStandalone: true })).standalone).toBe(true)
    expect(readEnvironment(fakeWindow({})).standalone).toBe(false)
  })

  it('needs a service worker, the push manager and notifications', () => {
    expect(readEnvironment(fakeWindow({ push: true }))).toMatchObject({ hasPush: true, permission: 'default' })
    expect(readEnvironment(fakeWindow({}))).toMatchObject({ hasPush: false, permission: 'unsupported' })
  })
})

describe('keyBytes', () => {
  it('turns the unpadded base64url key into its bytes', () => {
    const raw = Uint8Array.from([4, 255, 254, 0, 62, 63, 1])
    const encoded = Buffer.from(raw).toString('base64url')
    expect(Array.from(keyBytes(encoded))).toEqual(Array.from(raw))
  })
})
