// Where a product is looked for (ADR F0072): the supermarkets nearby, the
// internet, or both. Shown only when there is a choice.
import { useTranslation } from 'react-i18next'

export interface Where {
  markets: boolean
  internet: boolean
}

export function WhereToSearch({ where, disabled, onChange }: { where: Where; disabled?: boolean; onChange: (where: Where) => void }) {
  const { t } = useTranslation()
  const options = [['markets', 'marketPrices.markets'], ['internet', 'marketPrices.internet']] as const
  return (
    <fieldset className="space-y-1" disabled={disabled}>
      <legend className="text-sm font-medium">{t('marketPrices.where')}</legend>
      <div className="flex flex-wrap gap-x-5">
        {options.map(([key, label]) => (
          <label key={key} className="flex min-h-11 cursor-pointer items-center gap-2 text-sm sm:min-h-8">
            <input type="checkbox" className="size-4 cursor-pointer accent-primary" checked={where[key]}
              // One of them stays on: with neither there is nothing to search.
              onChange={(event) => onChange(key === 'markets'
                ? { markets: event.target.checked, internet: where.internet || !event.target.checked }
                : { internet: event.target.checked, markets: where.markets || !event.target.checked })} />
            {t(label)}
          </label>
        ))}
      </div>
      <p className="text-xs text-muted-foreground">{t('marketPrices.internetCost')}</p>
    </fieldset>
  )
}
