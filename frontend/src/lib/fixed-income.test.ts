import { beforeAll, describe, expect, it } from 'vitest'

import i18next, { type TFunction } from 'i18next'

import { canHaveMaturity, creditBondLabel, formatFixedIncomeRate, formatMaturity, isCreditBond, maturityState } from '@/lib/fixed-income'
import en from '@/locales/en.json'
import ptBR from '@/locales/pt-BR.json'
import type { FixedIncomeTerms } from '@/types'

const bundles = i18next.createInstance()
let pt: TFunction
let english: TFunction

beforeAll(async () => {
  await bundles.init({
    lng: 'pt-BR',
    resources: { en: { translation: en }, 'pt-BR': { translation: ptBR } },
    interpolation: { escapeValue: false },
  })
  pt = bundles.getFixedT('pt-BR') as unknown as TFunction
  english = bundles.getFixedT('en') as unknown as TFunction
})

function terms(over: Partial<FixedIncomeTerms>): FixedIncomeTerms {
  return { index: null, percent: null, spread: null, grace_period_date: null, issuer: null, tax_exempt: null, ...over }
}

describe('formatFixedIncomeRate', () => {
  it.each([
    [terms({ index: 'cdi', percent: 113 }), '113% CDI'],
    [terms({ index: 'cdi', percent: 100, spread: 1.5 }), '100% CDI + 1,5%'],
    [terms({ index: 'selic', percent: 100.0738 }), '100,07% Selic'],
    [terms({ index: 'ipca', spread: 7.9 }), 'IPCA + 7,9%'],
    [terms({ index: 'pre', spread: 14.52 }), 'Pré 14,52%'],
  ])('words %j in Portuguese', (value, expected) => {
    expect(formatFixedIncomeRate(value, pt, 'pt-BR')).toBe(expected)
  })

  it('uses the locale for numbers and words', () => {
    expect(formatFixedIncomeRate(terms({ index: 'pre', spread: 11.48 }), english, 'en-US')).toBe('Fixed 11.48%')
  })

  it.each([
    null,
    undefined,
    terms({}),
    terms({ index: 'cdi' }),
    terms({ index: 'ipca' }),
    terms({ index: 'pre' }),
  ])('says nothing it cannot read (%j)', (value) => {
    expect(formatFixedIncomeRate(value, pt, 'pt-BR')).toBeNull()
  })
})

describe('maturity', () => {
  const today = '2026-12-17'

  it('counts calendar days, across a month and a year', () => {
    expect(maturityState({ maturity_date: '2027-01-12' }, today)).toEqual({ days: 26, soon: true, past: false })
    expect(maturityState({ maturity_date: '2027-01-17' }, today)).toEqual({ days: 31, soon: false, past: false })
    expect(maturityState({ maturity_date: '2026-12-16' }, today)).toEqual({ days: -1, soon: false, past: true })
    expect(maturityState({ maturity_date: null }, today)).toBeNull()
  })

  it.each([
    ['2027-03-04', 'vence 04/03/2027'],
    ['2027-01-12', 'vence em 26 dias'],
    ['2026-12-18', 'vence em 1 dia'],
    ['2026-12-17', 'vence hoje'],
    ['2026-01-19', 'venceu 19/01/2026'],
  ])('words a maturity on %s', (maturity, expected) => {
    expect(formatMaturity({ maturity_date: maturity }, today, pt, 'pt-BR')).toBe(expected)
  })

  it('has no words without a date', () => {
    expect(formatMaturity({ maturity_date: null }, today, pt, 'pt-BR')).toBeNull()
  })

  it('belongs to fixed income only', () => {
    expect(canHaveMaturity('investment')).toBe(true)
    expect(['stock', 'reit', 'etf', 'real_estate', 'other'].some(canHaveMaturity)).toBe(false)
  })
})

describe('credit bonds', () => {
  const bond = (over: Partial<FixedIncomeTerms>) => ({
    index: null, percent: null, spread: null, grace_period_date: null, issuer: null, tax_exempt: null, ...over,
  }) as FixedIncomeTerms

  it('are CRIs, CRAs and debentures', () => {
    expect(['cri', 'cra', 'debentures'].every((subtype) => isCreditBond(bond({ subtype })))).toBe(true)
    expect(isCreditBond(bond({ subtype: 'cdb' }))).toBe(false)
    expect(isCreditBond(bond({}))).toBe(false)
    expect(isCreditBond(null)).toBe(false)
  })

  it('are told apart by their debtor, else their code', () => {
    expect(creditBondLabel(bond({ subtype: 'cri', code: '24I1980390', debtor: 'ACME' }))).toBe('ACME')
    expect(creditBondLabel(bond({ subtype: 'cri', code: '24I1980390' }))).toBe('24I1980390')
    expect(creditBondLabel(bond({ subtype: 'cdb', code: 'X', debtor: 'Y' }))).toBeNull()
  })
})
