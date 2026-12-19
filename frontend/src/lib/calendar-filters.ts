/**
 * The transaction list's filters, sent to the calendar (calendar_filters on
 * the backend). The calendar shows and totals what they match; its daily
 * balance stays the accounts'.
 */

export type FlagFilter = '' | 'all' | 'overdue' | 'soon'

export interface CalendarFilterState {
  categoryIds: string[]
  uncategorized: boolean
  payeeId: string
  groupId: string
  type: string
  status: string
  unpaid: boolean
  hideIgnored: boolean
  flag: string
  reimbursement: string
  from: string
  to: string
  minAmount: string
  maxAmount: string
  search: string
  tags: string[]
}

export interface CalendarFilterParams {
  category_ids?: string[]
  uncategorized?: boolean
  payee_id?: string
  group_id?: string
  type?: string
  status?: string
  unpaid_only?: boolean
  exclude_ignored?: boolean
  flagged?: boolean
  flag_due?: 'overdue' | 'soon'
  reimbursement?: string
  from?: string
  to?: string
  min_amount?: number
  max_amount?: number
  q?: string
  tags?: string[]
}

/** The query parameters, written exactly as the list writes them. */
export function calendarFilterParams(state: CalendarFilterState): CalendarFilterParams {
  return {
    category_ids: state.categoryIds.length > 0 ? state.categoryIds : undefined,
    uncategorized: state.uncategorized ? true : undefined,
    payee_id: state.payeeId || undefined,
    group_id: state.groupId || undefined,
    type: state.type || undefined,
    status: state.status || undefined,
    unpaid_only: state.unpaid || undefined,
    exclude_ignored: state.hideIgnored ? true : undefined,
    flagged: state.flag === 'all' ? true : undefined,
    flag_due: state.flag === 'overdue' || state.flag === 'soon' ? state.flag : undefined,
    reimbursement: state.reimbursement || undefined,
    from: state.from || undefined,
    to: state.to || undefined,
    min_amount: state.minAmount ? Number(state.minAmount) : undefined,
    max_amount: state.maxAmount ? Number(state.maxAmount) : undefined,
    q: state.search || undefined,
    tags: state.tags.length > 0 ? state.tags : undefined,
  }
}

/**
 * Whether a filter narrows what the calendar shows, so the page should say
 * its balance is still the accounts'. Hiding ignored rows does not count: they
 * are out of every total already, and it is on for most people all the time.
 */
export function calendarIsFiltered(state: CalendarFilterState): boolean {
  const params = calendarFilterParams({ ...state, hideIgnored: false })
  return Object.values(params).some((value) => value !== undefined)
}
