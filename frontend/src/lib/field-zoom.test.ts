import { readFileSync } from 'node:fs'
import path from 'node:path'
import { describe, expect, it } from 'vitest'

const root = path.resolve(import.meta.dirname, '../..')
const css = readFileSync(path.join(root, 'src/index.css'), 'utf8')
const html = readFileSync(path.join(root, 'index.html'), 'utf8')

describe('zoom on a phone', () => {
  it('keeps fields at 16px or more on touch, so Safari does not zoom into them', () => {
    const rule = css.match(/@media \(pointer: coarse\) \{([\s\S]*?)\n\}/)?.[1] ?? ''
    expect(rule).toMatch(/\binput:not\(/)
    expect(rule).toMatch(/\btextarea:not\(/)
    expect(rule).toMatch(/\bselect:not\(/)
    expect(rule).toContain('font-size: max(16px, 1rem)')
  })

  it('leaves pinch zoom available', () => {
    const viewport = html.match(/<meta name="viewport"[^>]*>/)?.[0]
    expect(viewport).toBeDefined()
    expect(viewport).not.toMatch(/maximum-scale|user-scalable/)
  })
})
