import { act } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useQuery } from '@tanstack/react-query'

import { LoadingNotice } from '@/components/loading-notice'
import { SLOW_AFTER, SlowLoadingNotice } from '@/components/slow-loading-notice'
import { renderWithProviders } from '@/test/utils'

const { auth, toast } = vi.hoisted(() => ({
  auth: { isLoading: false },
  toast: { loading: vi.fn(), dismiss: vi.fn() },
}))
vi.mock('sonner', () => ({ toast }))
vi.mock('@/contexts/auth-context', () => ({ useAuth: () => auth }))

function Page({ fetch, notice = false, initialData }: { fetch: () => Promise<string>; notice?: boolean; initialData?: string }) {
  const query = useQuery({ queryKey: ['page'], queryFn: fetch, initialData, staleTime: 0, retry: false })
  return notice && query.isLoading ? <LoadingNotice message="Quotes" /> : null
}

const wait = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms))
const never = () => new Promise<string>(() => {})
const show = (page?: React.ReactNode) => renderWithProviders(<><SlowLoadingNotice />{page}</>)

beforeEach(() => {
  vi.useFakeTimers()
  vi.clearAllMocks()
  auth.isLoading = false
})
afterEach(() => vi.useRealTimers())

describe('SlowLoadingNotice', () => {
  it.each([
    ['answers', (resolve: (value: string) => void) => resolve('x')],
    ['fails', (_: unknown, reject: (error: Error) => void) => reject(new Error('x'))],
  ])('shows once after a while, and goes when it %s', async (_, end) => {
    let finish = () => {}
    show(<Page fetch={() => new Promise((resolve, reject) => { finish = () => end(resolve, reject) })} />)
    await wait(SLOW_AFTER - 1000)
    expect(toast.loading).not.toHaveBeenCalled()
    await wait(5000)
    expect(toast.loading).toHaveBeenCalledTimes(1)
    expect(toast.loading).toHaveBeenCalledWith('Still loading… it is taking longer than usual.', expect.objectContaining({ duration: Infinity }))
    finish()
    await wait(1000)
    expect(toast.dismiss).toHaveBeenCalledTimes(1)
  })

  it('counts the session being checked', async () => {
    auth.isLoading = true
    show()
    await wait(SLOW_AFTER + 1000)
    expect(toast.loading).toHaveBeenCalledTimes(1)
  })

  it.each([
    ['data already on screen is refreshed', <Page fetch={never} initialData="x" />],
    ['the screen says what it waits for', <Page fetch={never} notice />],
    ['nothing loads', null],
  ])('stays quiet when %s', async (_, page) => {
    show(page)
    await wait(SLOW_AFTER * 3)
    expect(toast.loading).not.toHaveBeenCalled()
  })
})
