/// <reference types="node" />
import { spawnSync } from 'node:child_process'
import { mkdtempSync, readFileSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { afterAll, describe, expect, it } from 'vitest'

const FRONTEND = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..')
const SCRIPT = path.join(FRONTEND, 'docker-entrypoint.d/30-instance-branding.sh')
const TEMPLATE = path.join(FRONTEND, 'index.html')
const dir = mkdtempSync(path.join(tmpdir(), 'instance-page-'))
const posix = (file: string) => file.replace(/\\/g, '/')
const lf = (text: string) => text.replace(/\r\n/g, '\n')

/** Run the container's start script on the real index.html. */
function render(env: Record<string, string>): string {
  const out = path.join(dir, 'index.html')
  const run = spawnSync('sh', [posix(SCRIPT)], {
    env: { PATH: process.env.PATH, INDEX_TEMPLATE: posix(TEMPLATE), INDEX_FILE: posix(out), ...env },
    encoding: 'utf-8',
  })
  expect(run.status, run.stderr).toBe(0)
  return lf(readFileSync(out, 'utf-8'))
}

afterAll(() => rmSync(dir, { recursive: true, force: true }))

// The script runs in the Linux image; a Windows checkout may have no `sh`.
describe.skipIf(spawnSync('sh', ['-c', 'exit 0']).status !== 0)('the page as served (ADR F0007)', () => {
  it('is the build page when nothing is set', () => {
    const original = lf(readFileSync(TEMPLATE, 'utf-8'))
    expect(render({})).toBe(original)
    expect(render({ APP_NAME: 'Securo', APP_LOGO_PATH: '', APP_LANGUAGE: '' })).toBe(original)
  })

  it('carries the name, language and logo for link previews', () => {
    const page = render({
      APP_NAME: 'Meu Bolso',
      APP_LOGO_PATH: '/branding/logo.png',
      APP_LANGUAGE: 'pt-BR',
      FRONTEND_URL: 'https://example.com/',
    })
    expect(page).toContain('<html lang="pt-BR">')
    expect(page).toContain('<title>Meu Bolso</title>')
    expect(page).toContain('<meta property="og:title" content="Meu Bolso" />')
    expect(page).toContain('<meta property="og:image" content="https://example.com/api/branding/icon/512" />')
    expect(page).not.toContain('Securo')
  })

  it('names no image without a logo', () => {
    expect(render({ APP_NAME: 'Casa', FRONTEND_URL: 'https://example.com' })).not.toContain('og:image')
  })

  it('escapes the name', () => {
    const page = render({ APP_NAME: `A & B | "<script>" \\1 'x'` })
    expect(page).toContain('<title>A &amp; B | &quot;&lt;script&gt;&quot; \\1 &#39;x&#39;</title>')
  })

  it('ignores something that is not a language code', () => {
    expect(render({ APP_LANGUAGE: 'pt"><script>' })).toContain('<html lang="en">')
  })
})
