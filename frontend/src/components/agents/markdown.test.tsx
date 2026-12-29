import { describe, expect, it, vi } from 'vitest'
import { screen } from '@testing-library/react'

import { Markdown } from '@/components/agents/markdown'
import { renderWithProviders } from '@/test/utils'

// A chart's shares follow the workspace number format, which the app shell
// provides through the signed-in user.
vi.mock('@/hooks/use-display-locale', () => ({
  useDisplayLocale: () => 'en-US',
  useDateLocale: () => 'en-US',
}))

const fence = (body: string) => '```securo-chart\n' + body + '\n```'

describe('Markdown securo-chart blocks', () => {
  it('draws a chart in place of the code block, not inside it', () => {
    const spec = { type: 'breakdown', title: 'Where it went', data: [{ name: 'Rent', value: 3 }, { name: 'Food', value: 1 }] }
    renderWithProviders(<Markdown>{`Here it is.\n\n${fence(JSON.stringify(spec))}`}</Markdown>)
    const chart = screen.getByText('Where it went').closest('figure')!
    // In the <pre> it took the code block's frame, monospace font and whitespace.
    expect(chart.closest('pre')).toBeNull()
    expect(document.querySelector('pre')).toBeNull()
    expect(screen.getByText('Rent')).toBeInTheDocument()
  })

  it('keeps a body that is not JSON as a code block, so what the model sent stays readable', () => {
    renderWithProviders(<Markdown>{fence('{ not json')}</Markdown>)
    expect(screen.getByText('{ not json').closest('pre')).not.toBeNull()
  })
})

describe('Markdown changes an agent marked', () => {
  const badge = (text: string) => screen.getByText(text).parentElement!

  it('draws a marked gain in green and a marked loss in red, in a table too', () => {
    renderWithProviders(
      <Markdown showChanges>
        {'Today: ▲ +R$ 72,99 (+0,03%), 10 up.\n\n| Asset | Day |\n|---|---|\n| PLPL3 | ▼ -2,31% |\n| HASH11 | **▲ +3,00%** |'}
      </Markdown>,
    )
    expect(badge('+R$ 72,99 (+0,03%)')).toHaveClass('text-emerald-700')
    expect(badge('+3,00%')).toHaveClass('text-emerald-700')
    expect(badge('-2,31%')).toHaveClass('text-rose-700')
    expect(badge('-2,31%').closest('td')).not.toBeNull()
    // The badge draws its own arrow, and the text around it stays.
    expect(document.body.textContent).not.toMatch(/[▲▼]/)
    expect(document.body.textContent).toContain('Today: +R$ 72,99 (+0,03%), 10 up.')
  })

  it('leaves alone what was not marked, a zero and a mark that contradicts its sign', () => {
    renderWithProviders(<Markdown showChanges>{'Spending +15%; ▲ 0,00%; ▲ -2,00%; `▲ +1%`; ▲ soon'}</Markdown>)
    expect(document.querySelector('.text-emerald-700, .text-rose-700')).toBeNull()
    expect(document.body.textContent).toContain('Spending +15%; ▲ 0,00%; ▲ -2,00%; ▲ +1%; ▲ soon')
  })

  it('colours the signed amount a listed transaction ends with, without an arrow', () => {
    renderWithProviders(
      <Markdown showChanges>
        {'- Toys | Card (Ana) · 6363 | −R$ 15,50\n- **27/12:** Cashback | Card | +R$ 146,77\n- Rent | Bank | -US$ 1,00'}
      </Markdown>,
    )
    expect(screen.getByText('−R$ 15,50')).toHaveClass('text-rose-700')
    expect(screen.getByText('-US$ 1,00')).toHaveClass('text-rose-700')
    expect(screen.getByText('+R$ 146,77')).toHaveClass('text-emerald-700')
    expect(document.querySelector('svg')).toBeNull()
    expect(document.body.textContent).toContain('Toys | Card (Ana) · 6363 | −R$ 15,50')
  })

  it('leaves plain an amount that is not the end of an entry, has no sign or is zero', () => {
    renderWithProviders(
      <Markdown showChanges>{'- Spent +R$ 200,00\n- a | +R$ 5,00 more\n- Saved | R$ 90,00\n- b | +R$ 0,00\n- `c | +R$ 1,00`'}</Markdown>,
    )
    expect(document.querySelector('.text-emerald-700, .text-rose-700')).toBeNull()
  })

  it('leaves the amount plain in the chat', () => {
    renderWithProviders(<Markdown>{'Toys | Card | −R$ 15,50'}</Markdown>)
    expect(document.querySelector('.text-rose-700')).toBeNull()
  })

  it('draws no badge in the chat, where the mark was not asked for', () => {
    renderWithProviders(<Markdown>{'Groceries ▲ +15%'}</Markdown>)
    expect(screen.getByText('Groceries ▲ +15%')).toBeInTheDocument()
  })
})
