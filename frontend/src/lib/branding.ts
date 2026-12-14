/**
 * The instance's own name and logo (ADR F0007).
 *
 * Read once at startup from `/api/branding` (see `main.tsx`), before anyone
 * signs in: the sign-in screens, the tab and the installed app show it too.
 * Until it arrives, and on an instance that sets nothing, it is Securo's own.
 *
 * A small external store rather than a query, so `ShellLogo` and the i18n
 * post-processor can read it outside any provider.
 */
import { useSyncExternalStore } from 'react'

import type { Branding } from '@/lib/api'

export const DEFAULT_APP_NAME = 'Securo'

const DEFAULT_BRANDING: Branding = {
  name: DEFAULT_APP_NAME,
  logo_url: null,
  icon_url: null,
  apple_touch_icon_url: null,
}

let current: Branding = DEFAULT_BRANDING
const listeners = new Set<() => void>()

export function getBranding(): Branding {
  return current
}

export function setBranding(next: Partial<Branding> | null | undefined): void {
  const name = next?.name?.trim() || DEFAULT_APP_NAME
  const merged: Branding = {
    name,
    logo_url: next?.logo_url ?? null,
    icon_url: next?.icon_url ?? null,
    apple_touch_icon_url: next?.apple_touch_icon_url ?? null,
  }
  if (
    merged.name === current.name &&
    merged.logo_url === current.logo_url &&
    merged.icon_url === current.icon_url &&
    merged.apple_touch_icon_url === current.apple_touch_icon_url
  ) {
    return
  }
  current = merged
  listeners.forEach((listener) => listener())
}

export function subscribeBranding(listener: () => void): () => void {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

export function useBranding(): Branding {
  return useSyncExternalStore(subscribeBranding, getBranding, getBranding)
}

const DEFAULT_NAME_PATTERN = /\bSecuro\b/g

/**
 * The text with Securo's name replaced by the instance's. Only the
 * capitalised word is touched, so URLs and identifiers such as
 * `securo-finance` stay as they are.
 */
export function withAppName(text: string, name: string): string {
  if (!name || name === DEFAULT_APP_NAME || !text.includes(DEFAULT_APP_NAME)) return text
  return text.replace(DEFAULT_NAME_PATTERN, () => name)
}

/** Point the tab's title and icons at the instance's brand. */
export function applyBrandingToDocument(doc: Document, branding: Branding): void {
  doc.title = withAppName(doc.title || DEFAULT_APP_NAME, branding.name)
  if (branding.icon_url) {
    doc.querySelectorAll<HTMLLinkElement>('link[rel="icon"]').forEach((link) => {
      link.href = branding.icon_url!
      link.type = 'image/png'
      link.removeAttribute('sizes')
    })
  }
  if (branding.apple_touch_icon_url) {
    doc.querySelectorAll<HTMLLinkElement>('link[rel="apple-touch-icon"]').forEach((link) => {
      link.href = branding.apple_touch_icon_url!
    })
  }
}
