import { useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { AlertCircle, AlertTriangle, CheckCircle2, FileUp } from 'lucide-react'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Label } from '@/components/ui/label'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { useDateLocale, useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { extractApiError } from '@/lib/api-errors'
import { formatCurrency } from '@/lib/format'
import {
  fetchPayoutImports, importPayouts, previewPayoutImport, undoPayoutImport,
  type DuplicateChoice, type PayoutImport, type PayoutPerson,
} from '@/lib/payouts'

/** Statements in, payouts out: what would be added is shown before anything is saved. */
export function PayoutImportDialog({ open, people, onClose }: {
  open: boolean
  people: PayoutPerson[]
  onClose: () => void
}) {
  return (
    <Dialog open={open} onOpenChange={(next) => !next && onClose()}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-lg">
        {open && <ImportForm people={people} onClose={onClose} />}
      </DialogContent>
    </Dialog>
  )
}

function ImportForm({ people, onClose }: { people: PayoutPerson[]; onClose: () => void }) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const dateLocale = useDateLocale()
  const { mask } = usePrivacyMode()
  const queryClient = useQueryClient()
  const input = useRef<HTMLInputElement>(null)
  // B3's file doesn't say whose it is. With more than one person nothing is
  // assumed: the wrong one would file every payout under someone else.
  const [userId, setUserId] = useState(people.length === 1 ? people[0].user_id : '')
  const [files, setFiles] = useState<File[]>([])
  const [pick, setPick] = useState(0)
  const [duplicates, setDuplicates] = useState<DuplicateChoice>('keep_manual')

  const preview = useQuery({
    // `pick` tells apart two choices of files with the same names.
    queryKey: ['payouts', 'preview', userId, pick],
    queryFn: () => previewPayoutImport(userId, files),
    enabled: !!userId && files.length > 0,
    retry: false,
    staleTime: Infinity,
    gcTime: 0,
  })
  const data = files.length > 0 ? preview.data : undefined
  const failed = data?.files.some((file) => file.error) ?? false
  const skipped = duplicates === 'keep_manual' ? data?.duplicates.length ?? 0 : 0

  const mutation = useMutation({
    mutationFn: () => importPayouts(userId, files, duplicates),
    onSuccess: ({ created }) => {
      onClose()
      void queryClient.invalidateQueries({ queryKey: ['payouts'] })
      toast.success(t('payouts.imported', { total: created }))
    },
    onError: (error) => toast.error(extractApiError(error, t('common.error'))),
  })

  const day = (value: string | null) =>
    value ? new Date(`${value}T00:00:00`).toLocaleDateString(dateLocale) : ''
  const money = (value: string, currency: string) => mask(formatCurrency(Number(value), currency, locale))

  return (
    <>
      <DialogHeader>
        <DialogTitle>{t('payouts.importTitle')}</DialogTitle>
        <DialogDescription>{t('payouts.importHint')}</DialogDescription>
      </DialogHeader>
      <div className="min-w-0 space-y-4">
        {people.length > 1 && (
          <div className="space-y-2">
            <Label htmlFor="payout-import-person">{t('payouts.importPerson')}</Label>
            <Select value={userId} onValueChange={setUserId}>
              <SelectTrigger id="payout-import-person" className="w-full">
                <SelectValue placeholder={t('payouts.choosePerson')} />
              </SelectTrigger>
              <SelectContent>
                {people.map((person) => (
                  <SelectItem key={person.user_id} value={person.user_id}>{person.name}</SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        )}
        <div>
          <input
            ref={input}
            type="file"
            multiple
            accept=".xlsx,.pdf"
            className="sr-only"
            tabIndex={-1}
            aria-label={t('payouts.chooseFiles')}
            onChange={(event) => {
              setFiles([...(event.target.files ?? [])])
              setPick((count) => count + 1)
              // The same file can be picked again after it was corrected.
              event.target.value = ''
            }}
          />
          <Button type="button" variant="outline" className="w-full" onClick={() => input.current?.click()}>
            <FileUp size={16} aria-hidden="true" />
            {t('payouts.chooseFiles')}
          </Button>
        </div>

        {files.length > 0 && (
          <div aria-live="polite" className="space-y-3 text-sm">
            <ul className="space-y-2">
              {files.map((file, index) => {
                const read = data?.files[index]
                return (
                  <li key={`${file.name}-${index}`} className="flex items-start gap-2">
                    {read?.error ? (
                      <AlertCircle size={16} aria-hidden="true" className="mt-0.5 shrink-0 text-rose-700 dark:text-rose-400" />
                    ) : (
                      <CheckCircle2
                        size={16}
                        aria-hidden="true"
                        className={read ? 'mt-0.5 shrink-0 text-emerald-700 dark:text-emerald-400' : 'invisible mt-0.5 shrink-0'}
                      />
                    )}
                    <span className="min-w-0">
                      <span className="block truncate">{file.name}</span>
                      {read && (
                        <span className="block text-xs text-muted-foreground">
                          {read.error
                            ? t(`payouts.errors.${read.error}`)
                            : `${t(`payouts.sources.${read.source}`)} · ${day(read.first)} – ${day(read.last)}`}
                        </span>
                      )}
                    </span>
                  </li>
                )
              })}
            </ul>
            {!userId && <p className="text-muted-foreground">{t('payouts.choosePerson')}</p>}
            {preview.isFetching && <p role="status" className="text-muted-foreground">{t('common.loading')}</p>}
            {preview.isError && !preview.isFetching && (
              <p role="alert" className="text-rose-700 dark:text-rose-400">{extractApiError(preview.error, t('common.error'))}</p>
            )}
            {data && !failed && (
              <>
                <dl className="grid grid-cols-[1fr_auto] gap-x-4 gap-y-1 rounded-lg border border-border p-3">
                  <dt className="text-muted-foreground">{t('payouts.importNew')}</dt>
                  <dd className="text-end font-semibold tabular-nums">{data.new_count}</dd>
                  {data.totals.map(({ currency, amount }) => (
                    <div key={currency} className="contents">
                      <dt className="text-muted-foreground">{t('payouts.importTotal', { currency })}</dt>
                      <dd className="text-end tabular-nums">{money(amount, currency)}</dd>
                    </div>
                  ))}
                  <dt className="text-muted-foreground">{t('payouts.importExisting')}</dt>
                  <dd className="text-end tabular-nums">{data.existing_count}</dd>
                </dl>
                {data.duplicates.length > 0 && (
                  <div className="space-y-2">
                    <Label htmlFor="payout-duplicates">
                      {t('payouts.duplicates', { total: data.duplicates.length })}
                    </Label>
                    <ul className="max-h-28 overflow-y-auto text-xs text-muted-foreground">
                      {data.duplicates.map((row) => (
                        <li key={row.payout_id}>{row.code} · {day(row.date)} · {money(row.amount, row.currency)}</li>
                      ))}
                    </ul>
                    <Select value={duplicates} onValueChange={(value) => setDuplicates(value as DuplicateChoice)}>
                      <SelectTrigger id="payout-duplicates" className="w-full"><SelectValue /></SelectTrigger>
                      <SelectContent>
                        <SelectItem value="keep_manual">{t('payouts.keepManual')}</SelectItem>
                        <SelectItem value="replace_manual">{t('payouts.replaceManual')}</SelectItem>
                        <SelectItem value="keep_both">{t('payouts.keepBoth')}</SelectItem>
                      </SelectContent>
                    </Select>
                  </div>
                )}
                {(data.unread.length > 0 || data.year_gaps.length > 0) && (
                  <div className="flex items-start gap-2 text-xs text-muted-foreground">
                    <AlertTriangle size={16} aria-hidden="true" className="shrink-0 text-amber-700 dark:text-amber-400" />
                    <ul className="min-w-0 space-y-1">
                      {data.year_gaps.map((gap) => (
                        <li key={gap.year}>
                          {t('payouts.yearGap', { year: gap.year, amount: money(gap.missing, gap.currency) })}
                        </li>
                      ))}
                      {data.unread.map((row) => (
                        <li key={row.kind}>{t('payouts.unread', { kind: row.kind, total: row.count })}</li>
                      ))}
                    </ul>
                  </div>
                )}
              </>
            )}
          </div>
        )}
      </div>
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onClose}>{t('common.cancel')}</Button>
        <Button
          type="button"
          disabled={!data || failed || preview.isFetching || data.new_count - skipped === 0 || mutation.isPending}
          onClick={() => mutation.mutate()}
        >
          {mutation.isPending ? t('common.loading') : t('payouts.import')}
        </Button>
      </DialogFooter>
      <PastImports people={people} day={day} />
    </>
  )
}

/** Uploads made before, each of which can be taken back whole. */
function PastImports({ people, day }: { people: PayoutPerson[]; day: (value: string) => string }) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const { data: imports = [] } = useQuery({ queryKey: ['payouts', 'imports'], queryFn: fetchPayoutImports })
  const [asking, setAsking] = useState<string | null>(null)
  const mutation = useMutation({
    mutationFn: undoPayoutImport,
    onSuccess: () => {
      setAsking(null)
      void queryClient.invalidateQueries({ queryKey: ['payouts'] })
      toast.success(t('payouts.undone'))
    },
    onError: (error) => toast.error(extractApiError(error, t('common.error'))),
  })
  if (imports.length === 0) return null

  const aboutOf = (row: PayoutImport) => [
    t(`payouts.sources.${row.source}`),
    people.length > 1 ? people.find((person) => person.user_id === row.user_id)?.name : null,
    `${day(row.first)} – ${day(row.last)}`,
    row.count,
  ].filter(Boolean).join(' · ')

  return (
    <section aria-labelledby="payout-imports" className="min-w-0 border-t border-border pt-4">
      <h3 id="payout-imports" className="mb-2 text-sm font-semibold">{t('payouts.previousImports')}</h3>
      <ul className="max-h-48 space-y-2 overflow-y-auto text-sm">
        {imports.map((row) => (
          <li key={`${row.import_id}-${row.source}`} className="flex flex-wrap items-center justify-between gap-2">
            <span className="min-w-0">
              <span className="block">{day(row.imported_on)}</span>
              <span className="block text-xs text-muted-foreground">{aboutOf(row)}</span>
            </span>
            {asking === row.import_id ? (
              <span className="flex items-center gap-2">
                <span className="text-xs">{t('payouts.undoConfirm')}</span>
                <Button type="button" variant="outline" size="sm" onClick={() => setAsking(null)}>{t('common.cancel')}</Button>
                <Button
                  type="button"
                  variant="destructive"
                  size="sm"
                  disabled={mutation.isPending}
                  onClick={() => mutation.mutate(row.import_id)}
                >
                  {t('payouts.undo')}
                </Button>
              </span>
            ) : (
              <Button
                type="button"
                variant="ghost"
                size="sm"
                aria-label={`${t('payouts.undo')}: ${aboutOf(row)}`}
                onClick={() => setAsking(row.import_id)}
              >
                {t('payouts.undo')}
              </Button>
            )}
          </li>
        ))}
      </ul>
    </section>
  )
}
