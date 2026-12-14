import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import { i18nReady } from './lib/i18n'
import App from './App.tsx'
import { reloadOnStaleChunk } from './lib/reload-on-stale-chunk'
import { branding } from './lib/api'
import { applyBrandingToDocument, setBranding, subscribeBranding, getBranding } from './lib/branding'

reloadOnStaleChunk()

// The instance's name and logo (ADR F0007). Securo's own until it arrives;
// an instance that cannot answer keeps them.
subscribeBranding(() => applyBrandingToDocument(document, getBranding()))
branding.get().then(setBranding, () => undefined)

// Honour a persisted language before rendering any translated UI.
void i18nReady.then(() => {
  createRoot(document.getElementById('root')!).render(
    <StrictMode>
      <App />
    </StrictMode>,
  )
})
