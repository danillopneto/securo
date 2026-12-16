// The investments report (ADR F0011). Kept in its own file, types and request
// included, so the fork's report stays out of the shared `api.ts` and
// `types/index.ts`.
import type { TFunction } from 'i18next'

import api from '@/lib/api'
import { assetTypeKey } from '@/lib/asset-types'
import type { HoldingLike } from '@/lib/stock-market'

/** Decimal amounts arrive as strings. */
export interface InvestmentPosition extends HoldingLike {
  asset_id: string
  asset_class: string
  group_id: string | null
}

export interface Investments {
  primary_currency: string
  positions: InvestmentPosition[]
}

export async function fetchInvestments(): Promise<Investments> {
  const { data } = await api.get('/investments')
  return data
}

export function investmentClassName(t: TFunction, assetClass: string): string {
  if (assetClass === 'fixed_income') return t('investments.classFixedIncome')
  if (assetClass === 'reserve') return t('investments.classReserve')
  if (assetClass === 'other') return t('investments.classOther')
  return t(assetTypeKey(assetClass))
}

/** Titles go by the acronym the market uses (CDB, LCA); the rest have a name. */
export function investmentTypeName(t: TFunction, type: string): string {
  if (type === 'TREASURY') return t('investments.typeTreasury')
  if (type === 'DEBENTURES') return t('investments.typeDebentures')
  if (type === 'FIXED_INCOME') return t('investments.classFixedIncome')
  if (type === type.toUpperCase()) return type.replaceAll('_', ' ')
  return type === 'reserve' || type === 'other' ? investmentClassName(t, type) : t(assetTypeKey(type))
}
