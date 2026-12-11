import { useContext, useEffect, useState } from 'react'
import { WorkspaceContext } from '@/contexts/workspace-context'
import { currentMonth } from '@/lib/month-utils'
import { loadCategoryMonthsSettings, saveCategoryMonthsSettings, type CategoryMonthsSettings } from '@/lib/category-months'

export interface CategoryMonthsState {
  month: string
  setMonth: (month: string) => void
  settings: CategoryMonthsSettings
  setSettings: (settings: CategoryMonthsSettings) => void
}

/** The tab's month and options, the options kept per workspace in this browser. */
export function useCategoryMonthsState(): CategoryMonthsState {
  // Read without throwing: the reports page also renders in tests without a provider.
  const workspaceId = useContext(WorkspaceContext)?.current?.id ?? null
  const [month, setMonth] = useState(currentMonth)
  const [settings, setSettingsState] = useState(() => loadCategoryMonthsSettings(workspaceId))
  useEffect(() => {
    setSettingsState(loadCategoryMonthsSettings(workspaceId))
  }, [workspaceId])
  const setSettings = (next: CategoryMonthsSettings) => {
    setSettingsState(next)
    saveCategoryMonthsSettings(workspaceId, next)
  }
  return { month, setMonth, settings, setSettings }
}
