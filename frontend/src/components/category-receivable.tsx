// A category's spending owed back each month by a payee (ADR F0030): the
// badge and the button on the Categories page, and the dialog they open. Kept
// out of the shared categories form, so the page only gains two lines.
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { ReceiptText } from 'lucide-react'
import { toast } from 'sonner'

import { PayeeSelect } from '@/components/payee-select'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Hint } from '@/components/ui/tooltip'
import { useWorkspace } from '@/contexts/workspace-context'
import { payees as payeesApi, workspaces as workspacesApi } from '@/lib/api'
import { billError, billsApi, type CategoryReceivable } from '@/lib/bills'
import type { Category } from '@/types'

const QUERY_KEY = ['bills', 'category-receivables']
const NOBODY = '__nobody__'

/** The workspace's members by the name the bills page gives them. */
function useMembers(enabled: boolean) {
  const { current } = useWorkspace()
  const { data = [] } = useQuery({
    queryKey: ['workspace-members', current?.id],
    queryFn: () => workspacesApi.listMembers(current?.id as string),
    enabled: enabled && !!current,
  })
  return data.map((member) => ({ id: member.user_id, name: member.display_name || member.email.split('@')[0] }))
}

/** The workspace's settings by category, once; empty while the bills' module is off. */
function useReceivables() {
  const workspace = useWorkspace()
  // Called with care, and the API only when enabled: the Categories page's own
  // tests stub the workspace and the API without what this needs.
  const hasModule = (id: 'recurring' | 'payees') => workspace.hasModule?.(id) ?? false
  const on = hasModule('recurring')
  const { data = [] } = useQuery({ queryKey: QUERY_KEY, queryFn: () => billsApi.categoryReceivables(), enabled: on })
  const payeesOn = hasModule('payees')
  const { data: payees = [] } = useQuery({ queryKey: ['payees'], queryFn: () => payeesApi.list(), enabled: on && payeesOn })
  return { on, payeesOn, payees, settings: data }
}

function activeFor(settings: CategoryReceivable[], categoryId: string): CategoryReceivable | undefined {
  return settings.find((setting) => setting.category_id === categoryId && setting.is_active)
}

/** "To receive from Pai", beside the category's name, while it is on. */
export function CategoryReceivableBadge({ category }: { category: Category }) {
  const { t } = useTranslation()
  const { settings, payees } = useReceivables()
  const setting = activeFor(settings, category.id)
  if (!setting) return null
  const name = payees.find((payee) => payee.id === setting.payee_id)?.name ?? ''
  return (
    <span className="shrink-0 rounded border border-emerald-600/30 bg-emerald-50 px-1.5 py-0.5 text-[10px] font-medium text-emerald-800 dark:bg-emerald-500/15 dark:text-emerald-300">
      {t('bills.receivable.badge', { name })}
    </span>
  )
}

/** The button beside the pencil; green while the category is owed back. */
export function CategoryReceivableButton({ category }: { category: Category }) {
  const { t } = useTranslation()
  const { on, payeesOn, settings } = useReceivables()
  const [open, setOpen] = useState(false)
  // Owed back by a payee: there is nothing to pick from without the payees' module.
  if (!on || !payeesOn) return null
  const active = !!activeFor(settings, category.id)
  const label = t('bills.receivable.actionFor', { name: category.name })
  return (
    <>
      <Hint label={t('bills.receivable.title')}>
        <button
          type="button"
          aria-label={label}
          aria-pressed={active}
          className={`rounded-md p-1.5 transition-colors hover:bg-primary/5 ${
            active ? 'text-emerald-700 hover:text-emerald-800 dark:text-emerald-400' : 'text-muted-foreground hover:text-primary'
          }`}
          onClick={() => setOpen(true)}
        >
          <ReceiptText size={13} aria-hidden="true" />
        </button>
      </Hint>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-md">
          {open && (
            <ReceivableForm
              category={category}
              setting={settings.find((setting) => setting.category_id === category.id)}
              onClose={() => setOpen(false)}
            />
          )}
        </DialogContent>
      </Dialog>
    </>
  )
}

type DueRule = 'bill' | 'day'

function ReceivableForm({ category, setting, onClose }: {
  category: Category
  setting: CategoryReceivable | undefined
  onClose: () => void
}) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const { payees } = useReceivables()
  const members = useMembers(true)
  const [enabled, setEnabled] = useState(setting ? setting.is_active : true)
  const [payeeId, setPayeeId] = useState(setting?.payee_id ?? '')
  const [responsible, setResponsible] = useState(setting?.responsible_user_id ?? '')
  const [nextMonth, setNextMonth] = useState(setting?.next_month ?? false)
  const [due, setDue] = useState<DueRule>(setting?.due_day ? 'day' : 'bill')
  const [day, setDay] = useState(setting?.due_day ? String(setting.due_day) : '10')
  const dayNumber = /^\d{1,2}$/.test(day.trim()) ? Number(day.trim()) : NaN
  const dayValid = due === 'bill' || (dayNumber >= 1 && dayNumber <= 31)
  const payeeMissing = enabled && !payeeId

  const save = useMutation({
    mutationFn: () => billsApi.setCategoryReceivable(category.id, {
      payee_id: payeeId || null,
      responsible_user_id: responsible || null,
      next_month: nextMonth,
      due_day: due === 'day' ? dayNumber : null,
      is_active: enabled,
    }),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['bills'] })
      toast.success(t(enabled ? 'bills.receivable.saved' : 'bills.receivable.turnedOff'))
      onClose()
    },
    onError: (error) => toast.error(billError(error, t)),
  })
  // Turning off one never set up has nothing to save.
  const nothingToSave = !setting && !enabled

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault()
        if (payeeMissing || !dayValid || nothingToSave) return
        save.mutate()
      }}
    >
      <DialogHeader>
        <DialogTitle>{t('bills.receivable.title')}</DialogTitle>
        <DialogDescription>{t('bills.receivable.description', { name: category.name })}</DialogDescription>
      </DialogHeader>
      <div className="space-y-4 py-4 ps-1">
        <label className="flex cursor-pointer items-start gap-3">
          <input
            type="checkbox"
            checked={enabled}
            onChange={(event) => setEnabled(event.target.checked)}
            className="mt-0.5 h-4 w-4 shrink-0 rounded border-border"
          />
          <span className="text-sm font-medium text-foreground">{t('bills.receivable.enabled')}</span>
        </label>
        <fieldset disabled={!enabled} className="space-y-4 disabled:opacity-60">
          <div className="space-y-2">
            <Label id="receivable-payee-label" htmlFor="receivable-payee">{t('bills.receivable.payee')}</Label>
            <PayeeSelect
              id="receivable-payee"
              labelledBy="receivable-payee-label"
              value={payeeId}
              onChange={setPayeeId}
              payees={payees}
              disabled={!enabled}
              creatable
            />
            {payeeMissing && (
              <p className="text-xs text-rose-700 dark:text-rose-400">{t('bills.errors.bill_receivable_needs_payee')}</p>
            )}
          </div>
          <div className="space-y-2">
            <Label htmlFor="receivable-responsible">{t('bills.receivable.responsible')}</Label>
            <Select
              value={responsible || NOBODY}
              onValueChange={(value) => setResponsible(value === NOBODY ? '' : value)}
              disabled={!enabled}
            >
              <SelectTrigger id="receivable-responsible" className="w-full"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value={NOBODY}>{t('bills.form.none')}</SelectItem>
                {members.map((member) => (
                  <SelectItem key={member.id} value={member.id}>{member.name}</SelectItem>
                ))}
                {/* Kept while the member it names is not listed (left, or still loading). */}
                {responsible && !members.some((member) => member.id === responsible) && (
                  <SelectItem value={responsible}>{t('bills.form.none')}</SelectItem>
                )}
              </SelectContent>
            </Select>
          </div>
          <div className="space-y-2">
            <Label htmlFor="receivable-month">{t('bills.receivable.charge')}</Label>
            <Select value={nextMonth ? 'next' : 'same'} onValueChange={(value) => setNextMonth(value === 'next')} disabled={!enabled}>
              <SelectTrigger id="receivable-month" aria-describedby="receivable-month-hint" className="w-full"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value="same">{t('bills.receivable.sameMonth')}</SelectItem>
                <SelectItem value="next">{t('bills.receivable.nextMonth')}</SelectItem>
              </SelectContent>
            </Select>
            <p id="receivable-month-hint" className="text-xs text-muted-foreground">
              {t(nextMonth ? 'bills.receivable.nextMonthHint' : 'bills.receivable.sameMonthHint')}
            </p>
          </div>
          <div className="space-y-2">
            <Label htmlFor="receivable-due">{t('bills.receivable.due')}</Label>
            <div className="flex gap-2">
              <Select value={due} onValueChange={(value) => setDue(value as DueRule)} disabled={!enabled}>
                <SelectTrigger id="receivable-due" className="min-w-0 flex-1"><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="bill">{t('bills.receivable.dueBill')}</SelectItem>
                  <SelectItem value="day">{t('bills.receivable.dueDay')}</SelectItem>
                </SelectContent>
              </Select>
              {due === 'day' && (
                <Input
                  aria-label={t('bills.receivable.day')}
                  aria-invalid={!dayValid}
                  inputMode="numeric"
                  className="w-20"
                  value={day}
                  onChange={(event) => setDay(event.target.value)}
                />
              )}
            </div>
            {!dayValid && <p className="text-xs text-rose-700 dark:text-rose-400">{t('bills.receivable.dayInvalid')}</p>}
          </div>
        </fieldset>
        <p className="text-xs text-muted-foreground">{t('bills.receivable.help')}</p>
      </div>
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onClose}>{t('common.cancel')}</Button>
        <Button type="submit" disabled={save.isPending || payeeMissing || !dayValid || nothingToSave}>
          {t('common.save')}
        </Button>
      </DialogFooter>
    </form>
  )
}
