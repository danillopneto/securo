import { useTranslation } from 'react-i18next'
import { Label } from '@/components/ui/label'
import { MAX_STARTER_QUESTIONS, MAX_STARTER_QUESTION_LENGTH, parseQuestions, questionsFit } from '@/lib/starter-questions'

/** The agent form's own questions, one per line (ADR F0041). */
export function StarterQuestionsField({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  const { t } = useTranslation()
  const fits = questionsFit(parseQuestions(value))
  return (
    <div className="grid gap-2">
      <Label htmlFor="agent-questions">{t('agents.form.starterQuestions')}</Label>
      <textarea
        id="agent-questions"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        rows={3}
        aria-describedby="agent-questions-hint"
        aria-invalid={!fits}
        className="rounded-md border bg-card px-3 py-2 text-sm aria-invalid:border-destructive"
      />
      <p id="agent-questions-hint" className={`text-xs ${fits ? 'text-muted-foreground' : 'text-destructive'}`}>
        {t(fits ? 'agents.form.starterQuestionsHint' : 'agents.form.starterQuestionsLimit', {
          max: MAX_STARTER_QUESTIONS,
          length: MAX_STARTER_QUESTION_LENGTH,
        })}
      </p>
    </div>
  )
}
