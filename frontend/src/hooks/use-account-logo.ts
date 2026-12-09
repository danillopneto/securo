import { useQuery } from '@tanstack/react-query'

import { accounts } from '@/lib/api'

function toDataUrl(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(reader.result as string)
    reader.onerror = () => reject(reader.error)
    reader.readAsDataURL(blob)
  })
}

/**
 * An account's uploaded logo, as a data URL an <img> can show.
 *
 * Keyed by `logoId` and never stale: an upload mints a new id, so a cached
 * image can never be an outdated one, and refetching the account list does
 * not fetch every logo again. Kept outside the `['accounts']` key for the
 * same reason, since that key is invalidated after most edits. A data URL
 * rather than an object URL, so nothing needs revoking when the cache drops
 * it. Undefined while loading, when there is no logo, or when it failed:
 * callers fall back to the institution's logo or the account type's icon.
 */
export function useAccountLogo(accountId: string | undefined, logoId: string | null | undefined) {
  const { data } = useQuery({
    queryKey: ['account-logo', logoId],
    queryFn: async () => toDataUrl(await accounts.logo(accountId!)),
    enabled: !!accountId && !!logoId,
    staleTime: Infinity,
    retry: false,
  })
  return logoId ? data : undefined
}
