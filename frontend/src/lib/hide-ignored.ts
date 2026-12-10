/**
 * The "Hide ignored" preference, set from the Transactions page filters and
 * kept in this browser. The dashboard's transaction list and an account's
 * ledger follow it too, so one switch hides ignored rows on all three.
 */
export const HIDE_IGNORED_STORAGE_KEY = 'securo.transactions.hideIgnored'

export function readHideIgnored(): boolean {
  try {
    return localStorage.getItem(HIDE_IGNORED_STORAGE_KEY) === 'true'
  } catch {
    return false
  }
}

export function storeHideIgnored(next: boolean): void {
  try {
    localStorage.setItem(HIDE_IGNORED_STORAGE_KEY, String(next))
  } catch {
    // Private mode or a full quota: the filter still applies for this visit.
  }
}
