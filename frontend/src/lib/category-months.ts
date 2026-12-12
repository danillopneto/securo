// Categories by month (ADR F0004): the chosen categories' net amount per
// month, counting the accounts the viewer only tracks. Kept in its own
// file, types and request included, so the fork's report stays out of the
// shared `api.ts` and `types/index.ts`.
import api from '@/lib/api'

export interface CategoryMonthsRow {
  category_id: string
  label: string
  icon: string | null
  color: string | null
  // Decimal amounts arrive as strings; credits positive, debits negative.
  values: string[]
  total: string
}

export interface CategoryMonthsResponse {
  currency: string
  /** "YYYY-MM", oldest first, ending on the requested month. */
  months: string[]
  rows: CategoryMonthsRow[]
  totals: string[]
  total: string
}

/** One row behind a month: its part in one chosen category. */
export interface CategoryMonthTransaction {
  transaction_id: string
  date: string
  description: string
  account_id: string
  account_name: string
  category_id: string
  /** Signed, in the primary currency: credits positive, debits negative. */
  amount: string
}

export interface CategoryMonthTransactionsResponse {
  currency: string
  month: string
  items: CategoryMonthTransaction[]
  total: string
}

export const CATEGORY_MONTHS_OPTIONS = [6, 12, 24] as const

export interface CategoryMonthsSettings {
  categoryIds: string[]
  /** Empty means every account of the workspace. */
  accountIds: string[]
  months: number
}

const DEFAULT_SETTINGS: CategoryMonthsSettings = { categoryIds: [], accountIds: [], months: 12 }

/** Categories and accounts are the workspace's own, so the choice is kept per workspace. */
export function categoryMonthsSettingsKey(workspaceId: string | null | undefined): string {
  return `securo.reports.categoryMonths.${workspaceId ?? 'none'}`
}

function stringList(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((v): v is string => typeof v === 'string') : []
}

export function loadCategoryMonthsSettings(workspaceId: string | null | undefined): CategoryMonthsSettings {
  try {
    const stored = JSON.parse(localStorage.getItem(categoryMonthsSettingsKey(workspaceId)) ?? 'null')
    if (!stored || typeof stored !== 'object') return DEFAULT_SETTINGS
    return {
      categoryIds: stringList(stored.categoryIds),
      accountIds: stringList(stored.accountIds),
      months: (CATEGORY_MONTHS_OPTIONS as readonly number[]).includes(stored.months)
        ? stored.months
        : DEFAULT_SETTINGS.months,
    }
  } catch {
    return DEFAULT_SETTINGS
  }
}

export function saveCategoryMonthsSettings(workspaceId: string | null | undefined, settings: CategoryMonthsSettings): void {
  try {
    localStorage.setItem(categoryMonthsSettingsKey(workspaceId), JSON.stringify(settings))
  } catch {
    // Storage can be unavailable (private mode); the choice still applies.
  }
}

export async function fetchCategoryMonthsReport(
  month: string,
  settings: CategoryMonthsSettings,
): Promise<CategoryMonthsResponse> {
  const { data } = await api.get('/reports/category-months', {
    params: {
      month,
      months: settings.months,
      category_ids: settings.categoryIds,
      ...(settings.accountIds.length > 0 ? { account_ids: settings.accountIds } : {}),
    },
    // Repeated `category_ids=a&category_ids=b`, as FastAPI's list params expect.
    paramsSerializer: { indexes: null },
  })
  return data
}

/** The rows behind one month ("YYYY-MM"), read with the report's own rules so they add up to its total. */
export async function fetchCategoryMonthTransactions(
  month: string,
  settings: CategoryMonthsSettings,
): Promise<CategoryMonthTransactionsResponse> {
  const { data } = await api.get('/reports/category-months/transactions', {
    params: {
      month,
      category_ids: settings.categoryIds,
      ...(settings.accountIds.length > 0 ? { account_ids: settings.accountIds } : {}),
    },
    paramsSerializer: { indexes: null },
  })
  return data
}

/**
 * Mean of the closed months: those before `current` ("YYYY-MM", today's
 * month), which is still running and would pull the mean down.
 */
export function monthlyAverage(months: string[], totals: string[], current: string): number {
  const elapsed = months
    .map((month, i) => ({ month, value: Number(totals[i] ?? 0) }))
    .filter((entry) => entry.month < current)
  if (elapsed.length === 0) return 0
  return elapsed.reduce((sum, entry) => sum + entry.value, 0) / elapsed.length
}
