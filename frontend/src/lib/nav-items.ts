import {
  ArrowLeftRight,
  BarChart3,
  Building2,
  CalendarCheck,
  ChartCandlestick,
  HandCoins,
  Landmark,
  PiggyBank,
  Receipt,
  ReceiptText,
  Repeat,
  ScanSearch,
  SlidersHorizontal,
  Split,
  Tag,
  Target,
  Upload,
  Users,
} from 'lucide-react'
// Relative, not aliased: this file is pulled into the test project,
// which compiles without the `@/*` path mapping (see tsconfig.node.json).
import type { ModuleId } from './modules'

/**
 * Sidebar destinations. Lives outside `app-layout.tsx` so the filtering
 * below can be tested without mounting the whole layout.
 *
 * Every link carries the module it belongs to. That is what makes the
 * "a personal workspace shows exactly what it always showed" guarantee
 * checkable rather than aspirational.
 */
export type NavItem =
  | { type: 'link'; key: string; path: string; icon: React.ElementType; module: ModuleId; documentReading?: true; supermarketPrices?: true }
  | { type: 'separator'; labelKey: string }

export const navItems: NavItem[] = [
  // The dashboard ("Painel") is now reachable by clicking the Securo
  // logo + name in the sidebar header — no dedicated menu item to keep
  // the sidebar focused on the main destinations. Transactions sits
  // under `groupAccounts`, shown as "Activity": money that came, went or will.
  { type: 'separator', labelKey: 'nav.groupAccounts' },
  { type: 'link', key: 'transactions', path: '/transactions', icon: ArrowLeftRight, module: 'transactions' },
  { type: 'link', key: 'invoices', path: '/invoices', icon: Receipt, module: 'invoices' },
  // Bills to pay and receive (ADR F0019), built on the recurring module.
  { type: 'link', key: 'bills', path: '/bills', icon: CalendarCheck, module: 'recurring' },
  { type: 'link', key: 'accounts', path: '/accounts', icon: Building2, module: 'accounts' },
  { type: 'link', key: 'import', path: '/import', icon: Upload, module: 'import' },
  // What is done in a shop, phone in hand: before buying, and after.
  { type: 'separator', labelKey: 'nav.groupShopping' },
  // Comparing a product's price (ADR F0046): where documents are read, or the
  // supermarkets' prices are collected (ADR F0072).
  { type: 'link', key: 'priceCompare', path: '/price-compare', icon: ScanSearch, module: 'transactions', documentReading: true, supermarketPrices: true },
  // Receipts waiting for their transaction (ADR F0039): only where documents are read.
  { type: 'link', key: 'receipts', path: '/receipts', icon: ReceiptText, module: 'transactions', documentReading: true },
  { type: 'separator', labelKey: 'nav.groupAnalysis' },
  { type: 'link', key: 'reports', path: '/reports', icon: BarChart3, module: 'reports' },
  { type: 'link', key: 'assets', path: '/assets', icon: Landmark, module: 'assets' },
  // A second view of the assets module (ADR F0009), so it shares its switch.
  { type: 'link', key: 'stockMarket', path: '/stock-market', icon: ChartCandlestick, module: 'assets' },
  // What the assets paid (ADR F0012), under the same switch.
  { type: 'link', key: 'payouts', path: '/payouts', icon: HandCoins, module: 'assets' },
  { type: 'separator', labelKey: 'nav.groupSetup' },
  { type: 'link', key: 'budgets', path: '/budgets', icon: PiggyBank, module: 'budgets' },
  { type: 'link', key: 'goals', path: '/goals', icon: Target, module: 'goals' },
  { type: 'link', key: 'recurring', path: '/recurring', icon: Repeat, module: 'recurring' },
  { type: 'link', key: 'categories', path: '/categories', icon: Tag, module: 'categories' },
  { type: 'link', key: 'payees', path: '/payees', icon: Users, module: 'payees' },
  { type: 'link', key: 'splitGroups', path: '/groups', icon: Split, module: 'split_groups' },
  { type: 'link', key: 'rules', path: '/rules', icon: SlidersHorizontal, module: 'rules' },
]

/**
 * Drop links whose module is off, then drop any section header left
 * with nothing under it. Without the second pass, hiding a section's
 * only link leaves a floating heading.
 */
export function visibleNavItems(
  items: NavItem[],
  hasModule: (id: ModuleId) => boolean,
  readsDocuments = true,
  collectsPrices = false,
): NavItem[] {
  const kept = items.filter(
    (item) => item.type !== 'link' || (hasModule(item.module) && (readsDocuments || !item.documentReading || (collectsPrices && !!item.supermarketPrices))),
  )
  return kept.filter((item, index) => {
    if (item.type !== 'separator') return true
    // Links always follow their own header, so the item right after a
    // header is either one of its links or the next header.
    const next = kept[index + 1]
    return next !== undefined && next.type === 'link'
  })
}
