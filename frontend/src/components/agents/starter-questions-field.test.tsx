import { renderWithProviders, t } from '@/test/utils'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { AgentFormDialog } from '@/components/agents/agent-form-dialog'
import type { Agent } from '@/lib/api'

const api = vi.hoisted(() => ({ update: vi.fn(), create: vi.fn(), connections: { list: vi.fn() } }))
vi.mock('@/lib/api', () => ({ agents: api }))

const agent = {
  id: 'agent-1',
  name: 'Investments',
  system_prompt: '',
  connection_id: 'conn-1',
  temperature: 0.4,
  extra: { other: 1, starter_questions: ['one?', 'two?'] },
} as unknown as Agent

async function openForm() {
  renderWithProviders(<AgentFormDialog open onOpenChange={() => {}} providers={[]} agent={agent} />)
  const field = await screen.findByLabelText(t('agents.form.starterQuestions'))
  const save = screen.getByRole('button', { name: t('agents.form.save') })
  await waitFor(() => expect(save).toBeEnabled())
  return { field, save, user: userEvent.setup() }
}

describe("an agent's suggested questions in its form", () => {
  beforeEach(() => {
    vi.clearAllMocks()
    api.connections.list.mockResolvedValue([{ id: 'conn-1', name: 'Conn', is_default: true }])
    api.update.mockResolvedValue(agent)
  })

  it('shows them one per line and saves what was typed, keeping the other settings', async () => {
    const { field, save, user } = await openForm()
    expect(field).toHaveValue('one?\ntwo?')
    await user.type(field, '{Enter} three? {Enter}')
    await user.click(save)
    await waitFor(() => expect(api.update).toHaveBeenCalledTimes(1))
    expect(api.update.mock.calls[0][1].extra).toEqual({ other: 1, starter_questions: ['one?', 'two?', 'three?'] })
  })

  it('goes back to the general ones when left blank', async () => {
    const { field, save, user } = await openForm()
    await user.clear(field)
    await user.click(save)
    await waitFor(() => expect(api.update).toHaveBeenCalledTimes(1))
    expect(api.update.mock.calls[0][1].extra).toEqual({ other: 1 })
  })

  it('says the limit and does not save past it', async () => {
    const { field, save, user } = await openForm()
    await user.type(field, '{Enter}3{Enter}4{Enter}5{Enter}6')
    expect(field).toBeInvalid()
    expect(save).toBeDisabled()
    expect(screen.getByText(t('agents.form.starterQuestionsLimit', { max: 5, length: 200 }))).toBeInTheDocument()
  })
})
