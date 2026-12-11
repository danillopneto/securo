// The categories-by-month tab (ADR F0004): the chosen categories' net amount per
// month, across every account of the workspace, tracked ones included.
import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { AlertCircle, SlidersHorizontal } from 'lucide-react'
import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { accounts as accountsApi, categories as categoriesApi } from '@/lib/api'
import { extractApiError } from '@/lib/api-errors'
import { getAccountName, sortAccountsByDisplayName } from '@/lib/account-utils'
import { formatCurrency } from '@/lib/format'
import { currentMonth, monthLabel } from '@/lib/month-utils'
import type { CategoryMonthsState } from '@/hooks/use-category-months-state'
import { cn } from '@/lib/utils'
import {
  CATEGORY_MONTHS_OPTIONS,
  fetchCategoryMonthsReport,
  monthlyAverage,
} from '@/lib/category-months'
import { useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { useAuth } from '@/contexts/auth-context'
import { CategoryIcon } from '@/components/category-icon'
import { MonthStepper } from '@/components/month-stepper'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Skeleton } from '@/components/ui/skeleton'
import { Hint } from '@/components/ui/tooltip'

function capitalize(text: string) {
  return text.replace(/^\p{L}/u, (c) => c.toUpperCase())
}

function toggle(list: string[], id: string): string[] {
  return list.includes(id) ? list.filter((value) => value !== id) : [...list, id]
}

/** Month stepper and the options popover, rendered in the page header like the statement's. */
export function CategoryMonthsControls({ state }: { state: CategoryMonthsState }) {
  const { t, i18n } = useTranslation()
  const dateLocale = i18n.resolvedLanguage ?? i18n.language
  const { settings, setSettings } = state
  const { data: categoryList = [] } = useQuery({ queryKey: ['categories'], queryFn: categoriesApi.list })
  const { data: accountList = [] } = useQuery({ queryKey: ['accounts'], queryFn: () => accountsApi.list() })
  const sortedCategories = useMemo(
    // An ignored category reads nothing in the report, so it isn't offered.
    () => categoryList.filter((c) => !c.is_ignored).sort((a, b) => a.name.localeCompare(b.name)),
    [categoryList],
  )
  const sortedAccounts = useMemo(() => sortAccountsByDisplayName(accountList), [accountList])

  return (
    <div className="flex items-center gap-2">
      <MonthStepper
        value={state.month}
        onChange={state.setMonth}
        locale={dateLocale}
        prevLabel={t('common.previous')}
        nextLabel={t('common.next')}
      />
      <Popover>
        <Hint label={t('categoryMonths.settings')}>
          <PopoverTrigger asChild>
            <button
              type="button"
              aria-label={t('categoryMonths.settings')}
              className="h-8 w-8 shrink-0 flex items-center justify-center rounded-lg border border-border bg-card text-muted-foreground hover:text-foreground transition-colors"
            >
              <SlidersHorizontal size={16} />
            </button>
          </PopoverTrigger>
        </Hint>
        <PopoverContent align="end" className="w-72 space-y-4">
          <div>
            <p id="category-months-count" className="text-sm font-semibold mb-2">{t('categoryMonths.months')}</p>
            <div role="group" aria-labelledby="category-months-count" className="flex rounded-lg border border-border overflow-hidden">
              {CATEGORY_MONTHS_OPTIONS.map((n) => (
                <button
                  key={n}
                  type="button"
                  aria-pressed={settings.months === n}
                  onClick={() => setSettings({ ...settings, months: n })}
                  className={cn(
                    'flex-1 py-1.5 text-xs font-semibold transition-colors',
                    settings.months === n
                      ? 'bg-primary text-primary-foreground'
                      : 'text-muted-foreground hover:text-foreground hover:bg-muted/50',
                  )}
                >
                  {n}
                </button>
              ))}
            </div>
          </div>
          <fieldset>
            <legend className="text-sm font-semibold mb-2">{t('categoryMonths.categories')}</legend>
            <div className="max-h-48 overflow-y-auto space-y-1.5 pe-1">
              {sortedCategories.map((category) => (
                <label key={category.id} className="flex items-center gap-2.5 text-sm cursor-pointer">
                  <input
                    type="checkbox"
                    checked={settings.categoryIds.includes(category.id)}
                    onChange={() => setSettings({ ...settings, categoryIds: toggle(settings.categoryIds, category.id) })}
                    className="h-4 w-4 accent-primary"
                  />
                  <CategoryIcon icon={category.icon} color={category.color} size="xs" />
                  <span className="truncate">{category.name}</span>
                </label>
              ))}
            </div>
          </fieldset>
          <fieldset>
            <legend className="text-sm font-semibold mb-2">{t('categoryMonths.accounts')}</legend>
            <div className="max-h-48 overflow-y-auto space-y-1.5 pe-1">
              <label className="flex items-center gap-2.5 text-sm cursor-pointer">
                <input
                  type="checkbox"
                  checked={settings.accountIds.length === 0}
                  onChange={() => setSettings({ ...settings, accountIds: [] })}
                  className="h-4 w-4 accent-primary"
                />
                {t('categoryMonths.allAccounts')}
              </label>
              {sortedAccounts.map((account) => (
                <label key={account.id} className="flex items-center gap-2.5 text-sm cursor-pointer">
                  <input
                    type="checkbox"
                    checked={settings.accountIds.includes(account.id)}
                    onChange={() => setSettings({ ...settings, accountIds: toggle(settings.accountIds, account.id) })}
                    className="h-4 w-4 accent-primary"
                  />
                  <span className="truncate">{getAccountName(account)}</span>
                </label>
              ))}
            </div>
          </fieldset>
        </PopoverContent>
      </Popover>
    </div>
  )
}

export function CategoryMonthsReport({ state }: { state: CategoryMonthsState }) {
  const { t, i18n } = useTranslation()
  const locale = useDisplayLocale()
  const dateLocale = i18n.resolvedLanguage ?? i18n.language
  const { mask } = usePrivacyMode()
  const { user } = useAuth()
  const { month, settings } = state
  const hasCategories = settings.categoryIds.length > 0

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['reports', 'category_months', month, settings],
    queryFn: () => fetchCategoryMonthsReport(month, settings),
    enabled: hasCategories,
    placeholderData: keepPreviousData,
  })

  if (!hasCategories) {
    return (
      <div className="bg-card rounded-xl border border-border shadow-sm px-6 py-10 text-center">
        <p className="text-sm text-muted-foreground">{t('categoryMonths.chooseCategories')}</p>
      </div>
    )
  }

  if (isError) {
    return (
      <div className="flex items-center justify-between gap-3 bg-rose-50 dark:bg-rose-500/10 border border-rose-200 dark:border-rose-500/30 rounded-lg px-4 py-2.5">
        <div className="flex items-center gap-2.5 min-w-0">
          <AlertCircle size={16} className="shrink-0 text-rose-600 dark:text-rose-400" />
          <span className="text-sm text-rose-900 dark:text-rose-200 truncate">
            {extractApiError(error, t('reports.loadError'))}
          </span>
        </div>
        <button
          type="button"
          onClick={() => refetch()}
          className="shrink-0 text-sm font-semibold text-rose-600 dark:text-rose-400 hover:underline"
        >
          {t('common.retry')}
        </button>
      </div>
    )
  }

  if (isLoading || !data) {
    return (
      <div className="bg-card rounded-xl border border-border shadow-sm p-4 space-y-3">
        {Array.from({ length: 6 }, (_, i) => (
          <Skeleton key={i} className="h-8 w-full" />
        ))}
      </div>
    )
  }

  const currency = data.currency ?? user?.preferences?.currency_display ?? 'BRL'
  const money = (value: number | string) => mask(formatCurrency(Number(value), currency, locale))
  const shortMonth = (key: string) => {
    const [y, m] = key.split('-').map(Number)
    return new Date(y, m - 1, 2).toLocaleDateString(dateLocale, { month: 'short', year: '2-digit' })
  }
  const chartData = data.months.map((key, i) => ({ key, label: shortMonth(key), value: Number(data.totals[i]) }))
  const average = monthlyAverage(data.months, data.totals, currentMonth())
  // Newest month first in the table, as people read it.
  const tableIndexes = data.months.map((_, i) => i).reverse()

  return (
    <div className="space-y-4">
      <p className="text-xs text-muted-foreground">{t('categoryMonths.note')}</p>

      <div className="grid grid-cols-2 gap-3">
        <div className="bg-card rounded-xl border border-border shadow-sm px-4 py-3">
          <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">{t('categoryMonths.periodTotal')}</p>
          <p className="mt-1 text-lg font-semibold tabular-nums text-foreground">{money(data.total)}</p>
        </div>
        <div className="bg-card rounded-xl border border-border shadow-sm px-4 py-3">
          <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">{t('categoryMonths.average')}</p>
          <p className="mt-1 text-lg font-semibold tabular-nums text-foreground">{money(average)}</p>
          <p className="text-xs text-muted-foreground">{t('categoryMonths.averageHint')}</p>
        </div>
      </div>

      <div className="bg-card rounded-xl border border-border shadow-sm p-4">
        <div className="h-56" role="img" aria-label={t('categoryMonths.chartLabel')}>
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={chartData} margin={{ top: 8, right: 8, bottom: 0, left: 8 }}>
              <CartesianGrid vertical={false} strokeDasharray="3 3" className="stroke-border" />
              <XAxis dataKey="label" tickLine={false} axisLine={false} fontSize={12} />
              <YAxis
                tickLine={false}
                axisLine={false}
                fontSize={12}
                width={72}
                tickFormatter={(value: number) => mask(formatCurrency(value, currency, locale))}
              />
              <Tooltip
                cursor={{ fillOpacity: 0.08 }}
                formatter={(value) => money(Number(value))}
                labelFormatter={(_, payload) => {
                  const key = payload?.[0]?.payload?.key as string | undefined
                  return key ? capitalize(monthLabel(key, dateLocale)) : ''
                }}
              />
              <Bar dataKey="value" name={t('categoryMonths.total')} radius={[4, 4, 0, 0]}>
                {chartData.map((entry) => (
                  <Cell key={entry.key} fill={entry.value < 0 ? 'rgb(244 63 94)' : 'rgb(16 185 129)'} />
                ))}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
      </div>

      <div className="bg-card rounded-xl border border-border shadow-sm overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="bg-muted">
              <th scope="col" className="sticky start-0 z-[1] bg-muted px-4 py-2 text-start text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                {t('categoryMonths.month')}
              </th>
              {data.rows.map((row) => (
                <th key={row.category_id} scope="col" className="px-3 py-2 text-end text-xs font-semibold text-foreground whitespace-nowrap">
                  <span className="inline-flex items-center gap-1.5">
                    <CategoryIcon icon={row.icon} color={row.color} size="xs" />
                    {row.label}
                  </span>
                </th>
              ))}
              <th scope="col" className="px-4 py-2 text-end text-xs font-semibold text-foreground">{t('categoryMonths.total')}</th>
            </tr>
          </thead>
          <tbody>
            {tableIndexes.map((i) => (
              <tr key={data.months[i]} className="border-t border-border hover:bg-muted/30 transition-colors">
                <th scope="row" className="sticky start-0 z-[1] bg-card px-4 py-2 text-start font-normal whitespace-nowrap">
                  {capitalize(monthLabel(data.months[i], dateLocale))}
                </th>
                {data.rows.map((row) => (
                  <td key={row.category_id} className="px-3 py-2 text-end tabular-nums whitespace-nowrap">
                    {money(row.values[i])}
                  </td>
                ))}
                <td className="px-4 py-2 text-end font-semibold tabular-nums whitespace-nowrap">{money(data.totals[i])}</td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr className="border-t-2 border-border">
              <th scope="row" className="sticky start-0 z-[1] bg-card px-4 py-3 text-start font-semibold text-foreground">
                {t('categoryMonths.total')}
              </th>
              {data.rows.map((row) => (
                <td key={row.category_id} className="px-3 py-3 text-end font-semibold tabular-nums whitespace-nowrap">
                  {money(row.total)}
                </td>
              ))}
              <td className="px-4 py-3 text-end font-semibold tabular-nums whitespace-nowrap">{money(data.total)}</td>
            </tr>
          </tfoot>
        </table>
      </div>
    </div>
  )
}
