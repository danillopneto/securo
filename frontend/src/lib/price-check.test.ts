import { describe, expect, it } from 'vitest'

import { conclude, productLabel, type Listing, type PriceCheck } from '@/lib/price-check'

const listing = (price: string, over: Partial<Listing> = {}): Listing => ({
  title: 't', shop: 's', price, unit_price: null, unit: null, units: null, each: null, url: null, thumbnail: null,
  verdict: 'same', cheapest: false, suspicious: false, ...over,
})
const check = (store_price: string | null, same: Listing[]) => ({ store_price, same, searched_at: '2026-03-10T17:32:00Z' }) as PriceCheck

describe('conclude', () => {
  it('compares the tag with the cheapest certain listing, to the cent', () => {
    const online = [listing('34.99', { cheapest: true }), listing('9.90', { suspicious: true })]
    expect(conclude(check('44.90', online))).toEqual({ kind: 'onlineCheaper', amount: 9.91 })
    expect(conclude(check('30.00', online))).toEqual({ kind: 'storeCheaper', amount: 4.99 })
    expect(conclude(check('34.99', online))).toEqual({ kind: 'equal' })
    expect(conclude(check(null, online))).toEqual({ kind: 'onlineOnly', amount: 34.99 })
  })

  it('never concludes from a doubtful price alone', () => {
    expect(conclude(check('44.90', [listing('9.90', { suspicious: true })]))).toEqual({ kind: 'notFound' })
    expect(conclude(check('44.90', []))).toEqual({ kind: 'notFound' })
    expect(conclude({ ...check('44.90', []), searched_at: null })).toEqual({ kind: 'notSearched' })
  })
})

it('says each part of the product once', () => {
  expect(productLabel({ name: 'Leite Ninho 380 g', brand: 'ninho', line: null, size: '380 g' })).toBe('Leite Ninho 380 g')
  expect(productLabel({ name: 'Omolete', brand: 'Omo', line: null, size: null })).toBe('Omolete Omo')
  expect(productLabel(null)).toBe('')
})
