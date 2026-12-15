import type { Asset } from '@/types'

/** Every type a holding can have, in the order the pickers list them. */
export const ASSET_TYPES = [
  'stock', 'reit', 'bdr', 'etf', 'crypto', 'fund',
  'real_estate', 'vehicle', 'valuable', 'investment', 'other',
] as const

// What a bank or a broker can report: never a house, a car or a painting.
const SYNCED_TYPES: readonly string[] = ['stock', 'reit', 'bdr', 'etf', 'fund', 'crypto', 'other']

/** The translation key of a type's name: `real_estate` is `assets.typeRealEstate`. */
export function assetTypeKey(type: string): string {
  const known = (ASSET_TYPES as readonly string[]).includes(type) ? type : 'other'
  return `assets.type${known.replace(/(^|_)([a-z])/g, (_, _sep, c: string) => c.toUpperCase())}`
}

/**
 * The types offered for a synced holding (ADR F0010). The generic
 * "investment" is left out for one priced on the market: the next sync
 * replaces it with what the provider reports.
 */
export function syncedTypeOptions(asset: Pick<Asset, 'type' | 'valuation_method'>): string[] {
  const options = asset.valuation_method === 'market_price'
    ? [...SYNCED_TYPES]
    : [...SYNCED_TYPES, 'investment']
  return options.includes(asset.type) ? options : [asset.type, ...options]
}

/** Whether the person can type this holding's average price: no purchase history gives it. */
export function canEnterAveragePrice(asset: Asset): boolean {
  return asset.connection_id != null
    && asset.valuation_method === 'market_price'
    && !asset.is_sold
    && (asset.units ?? 0) > 0
    && (asset.average_price == null || !!asset.average_price_entered)
    && (asset.transaction_count ?? 0) === 0
}
