import { act } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'

import { AuthBrandPanel } from '@/components/auth-brand-panel'
import { ShellLogo } from '@/components/shell-logo'
import { applyBrandingToDocument, setBranding } from '@/lib/branding'
import i18n from '@/lib/i18n'
import { renderWithProviders } from '@/test/utils'

afterEach(() => {
  act(() => setBranding(null))
})

describe('instance branding (ADR F0007)', () => {
  it("draws the instance's logo instead of the shell", () => {
    act(() => setBranding({ name: 'Casa', logo_url: '/api/branding/logo?v=abc' }))
    const { container } = renderWithProviders(<ShellLogo size={32} className="text-primary" />)

    const img = container.querySelector('img')!
    expect(img).toHaveAttribute('src', '/api/branding/logo?v=abc')
    expect(img).toHaveAttribute('alt', '')
    expect(img).toHaveAttribute('width', '32')
    expect(container.querySelector('svg')).toBeNull()
  })

  it('keeps the shell without a logo', () => {
    const { container } = renderWithProviders(<ShellLogo />)
    expect(container.querySelector('svg')).toBeInTheDocument()
    expect(container.querySelector('img')).toBeNull()
  })

  it('names the instance on the sign-in panel', () => {
    act(() => setBranding({ name: 'Casa' }))
    const { getByText } = renderWithProviders(<AuthBrandPanel />)
    expect(getByText('Casa')).toBeInTheDocument()
  })

  it('puts the name in every translated string that says Securo', () => {
    expect(i18n.t('app.name')).toBe('Securo')
    act(() => setBranding({ name: 'Casa' }))
    expect(i18n.t('app.name')).toBe('Casa')
  })

  it('points the tab title and icons at the brand', () => {
    document.head.innerHTML =
      '<link rel="icon" type="image/x-icon" href="/favicon.ico" />' +
      '<link rel="icon" type="image/png" sizes="32x32" href="/favicon-32x32.png" />' +
      '<link rel="apple-touch-icon" href="/apple-touch-icon.png" />'
    document.title = 'Securo'

    applyBrandingToDocument(document, {
      name: 'Casa',
      logo_url: '/api/branding/logo?v=1',
      icon_url: '/api/branding/icon/32?v=1',
      apple_touch_icon_url: '/api/branding/icon/180?v=1',
    })

    expect(document.title).toBe('Casa')
    document.querySelectorAll('link[rel="icon"]').forEach((link) => {
      expect(link.getAttribute('href')).toBe('/api/branding/icon/32?v=1')
    })
    expect(document.querySelector('link[rel="apple-touch-icon"]')).toHaveAttribute('href', '/api/branding/icon/180?v=1')
  })
})
