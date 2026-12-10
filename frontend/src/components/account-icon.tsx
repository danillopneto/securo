import { useState } from 'react'
import { Building2 } from 'lucide-react'
import { getAccountTypeConfig } from '@/lib/account-type-config'
import { cn } from '@/lib/utils'
import { useAccountLogo } from '@/hooks/use-account-logo'

const SIZES = {
  xs: { tile: 'w-5 h-5', icon: 11 },
  sm: { tile: 'w-6 h-6', icon: 12 },
  md: { tile: 'w-8 h-8', icon: 14 },
  lg: { tile: 'w-10 h-10', icon: 18 },
} as const

type AccountIconProps = {
  account: { id?: string; type: string; institution_logo_url?: string | null; logo_id?: string | null }
  size?: keyof typeof SIZES
  className?: string
}

/**
 * Renders the account's own uploaded logo, else its institution's logo, else
 * the colored account-type icon. The image's `onError` swaps to the type icon
 * so a broken/blocked logo URL never leaves an empty tile.
 *
 * Only an account with an uploaded logo reads the query cache, so the common
 * case (no logo of its own) costs no hook and needs no QueryClient.
 */
export function AccountIcon(props: AccountIconProps) {
  const { account } = props
  if (account.id && account.logo_id) {
    return <UploadedLogoIcon {...props} accountId={account.id} logoId={account.logo_id} />
  }
  return <IconTile {...props} />
}

function UploadedLogoIcon({
  accountId,
  logoId,
  ...props
}: AccountIconProps & { accountId: string; logoId: string }) {
  const uploaded = useAccountLogo(accountId, logoId)
  // Until it loads, or if it can't, the institution's logo or the type icon.
  return <IconTile {...props} uploaded={uploaded} />
}

function IconTile({
  account,
  size = 'md',
  className,
  uploaded,
}: AccountIconProps & { uploaded?: string }) {
  // Belongs to the institution's URL only: an uploaded logo is a data URL
  // Securo re-encoded, and a failed institution image must not hide it.
  const [errored, setErrored] = useState(false)
  const cfg = getAccountTypeConfig(account.type)
  const Icon = cfg.icon
  const logo = uploaded ?? (errored ? null : account.institution_logo_url)
  const { tile, icon } = SIZES[size]

  return (
    <div
      className={cn(
        tile,
        'rounded-lg flex items-center justify-center overflow-hidden shrink-0',
        logo ? 'bg-white border border-border' : cfg.bg,
        className,
      )}
    >
      {logo ? (
        <img
          src={logo}
          alt=""
          className="w-full h-full object-contain"
          onError={() => { if (!uploaded) setErrored(true) }}
        />
      ) : (
        <Icon size={icon} className={cfg.color} />
      )}
    </div>
  )
}

/**
 * Institution logo for a bank connection header. Falls back to a generic
 * bank icon when no logo is stored or the image fails to load.
 */
export function ConnectionLogo({
  logoUrl,
  className,
}: {
  logoUrl?: string | null
  className?: string
}) {
  const [errored, setErrored] = useState(false)
  const showImage = !!logoUrl && !errored

  return (
    <div
      className={cn(
        'w-8 h-8 rounded-lg flex items-center justify-center overflow-hidden shrink-0',
        showImage ? 'bg-white border border-border' : 'bg-muted',
        className,
      )}
    >
      {showImage ? (
        <img
          src={logoUrl!}
          alt=""
          className="w-full h-full object-contain"
          onError={() => setErrored(true)}
        />
      ) : (
        <Building2 size={14} className="text-muted-foreground" />
      )}
    </div>
  )
}
