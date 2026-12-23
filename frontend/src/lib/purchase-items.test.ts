import { describe, expect, it, vi } from 'vitest'

import { readTypedAmount } from '@/lib/format'
import { checkOf, contentOf, draftOf, emptyItem, itemErrors, withAmount, type PurchaseItemsContent } from '@/lib/purchase-items'

vi.mock('@/lib/api', () => ({ default: {} }))

const read = (text: string) => readTypedAmount(text, 'pt-BR')
const CONTENT: PurchaseItemsContent = {
  items: [
    { description: 'ALHO KG', quantity: '0.250', unit: 'KG', unit_price: '39.9000', amount: '9.98' },
    { description: 'Batata', quantity: null, unit: null, unit_price: null, amount: null },
  ],
  currency: 'BRL', total: '8.98', discount: '1.00', extra: '0',
}

describe('a draft', () => {
  it('comes back as it was, in the workspace notation', () => {
    const draft = draftOf(CONTENT, 'pt-BR')
    expect(draft.items[0]).toMatchObject({ quantity: '0,25', unitPrice: '39,90', amount: '9,98' })
    expect(draft).toMatchObject({ total: '8,98', discount: '1,00', extra: '' })
    expect(contentOf(draft, read)).toEqual({ ...CONTENT, extra: '0' })
  })

  it('drops an empty line and refuses one it cannot read', () => {
    const draft = draftOf(CONTENT, 'pt-BR')
    expect(contentOf({ ...draft, items: [...draft.items, emptyItem()] }, read)?.items).toHaveLength(2)
    expect(contentOf({ ...draft, items: [{ ...draft.items[0], amount: '9,x' }] }, read)).toBeNull()
    expect(contentOf({ ...draft, total: '-3' }, read)).toBeNull()
  })

  it('says what is wrong with a line', () => {
    expect(itemErrors({ ...emptyItem(), amount: '3', quantity: '0' }, read)).toEqual(['description', 'quantity'])
    expect(itemErrors({ ...emptyItem(), description: 'Vasilhame', amount: '-2,00' }, read)).toEqual([])
  })

  it('works out the price from the quantity', () => {
    const item = { ...emptyItem(), description: 'Alho', quantity: '0,25', unitPrice: '39,90', amount: '1' }
    expect(withAmount(item, read, 'pt-BR').amount).toBe('9,98')
    expect(withAmount({ ...item, quantity: '' }, read, 'pt-BR').amount).toBe('1')
  })
})

describe('checkOf', () => {
  it('counts discounts and added charges, without float noise', () => {
    const line = (amount: string) => ({ ...emptyItem(), description: 'x', amount })
    const draft = { items: [line('0,10'), line('0,20')], currency: 'BRL', total: '0,30', discount: '', extra: '' }
    expect(checkOf(draft, read)).toEqual({ sum: 0.3, difference: 0 })
    expect(checkOf({ ...draft, discount: '0,05', extra: '0,02' }, read).difference).toBe(0.03)
    expect(checkOf({ ...draft, total: '0,25' }, read).difference).toBe(-0.05)
    expect(checkOf({ ...draft, total: '' }, read).difference).toBeNull()
  })
})
