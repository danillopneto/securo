// Which changes a token for an outside AI app may make (ADR F0044). Nothing is
// checked at first, and a tool added to Securo later is never in an old token.
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Loader2 } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { agents } from '@/lib/api'

export function McpChangeToolsField({ value, onChange, disabled }: {
  value: string[]
  onChange: (tools: string[]) => void
  disabled: boolean
}) {
  const { t, i18n } = useTranslation()
  const { data, isError, refetch } = useQuery({
    queryKey: ['mcp-change-tools'],
    queryFn: () => agents.mcpTokens.changeTools(),
  })

  if (isError) {
    return (
      <div role="alert" className="flex flex-wrap items-center gap-2 text-sm text-destructive">
        {t('agents.mcpExternal.toolsFailed')}
        <Button type="button" variant="outline" size="sm" onClick={() => refetch()}>{t('common.retry')}</Button>
      </div>
    )
  }
  if (!data) return <Loader2 className="h-4 w-4 animate-spin text-muted-foreground" aria-label={t('common.loading')} />

  const tools = data
    .map((name) => {
      const kind = name.replace(/^propose_/, '')
      // The chat's cards already name most changes; a tool nobody named shows its own name.
      return { name, label: t([`agents.mcpExternal.toolNames.${kind}`, `agents.proposal.kind.${kind}`], { defaultValue: name }) }
    })
    .sort((a, b) => a.label.localeCompare(b.label, i18n.language))
  const all = value.length === tools.length

  return (
    <fieldset disabled={disabled} className="space-y-2">
      <legend className="text-sm font-medium">{t('agents.mcpExternal.chooseTools')}</legend>
      <p className="text-xs text-muted-foreground">{t('agents.mcpExternal.chooseToolsHint')}</p>
      <Button type="button" variant="outline" size="sm" onClick={() => onChange(all ? [] : data)}>
        {t(all ? 'agents.mcpExternal.uncheckAll' : 'agents.mcpExternal.checkAll')}
      </Button>
      <div className="grid rounded-lg border border-border p-1 sm:grid-cols-2">
        {tools.map(({ name, label }) => (
          <label key={name} className="flex min-h-11 cursor-pointer items-center gap-2 rounded-md px-2 text-sm hover:bg-muted/50 sm:min-h-8">
            <input
              type="checkbox"
              className="h-4 w-4 shrink-0 accent-primary"
              checked={value.includes(name)}
              onChange={(e) => onChange(e.target.checked ? [...value, name] : value.filter((other) => other !== name))}
            />
            {label}
          </label>
        ))}
      </div>
    </fieldset>
  )
}
