import { useTranslation } from 'react-i18next'
import {
  CreditCard,
  Fingerprint,
  HardDriveDownload,
  History,
  KeyRound,
  KeySquare,
  Landmark,
  LockKeyhole,
  ShieldCheck,
} from 'lucide-react'
import {
  DropdownMenuItem,
  DropdownMenuPortal,
  DropdownMenuSub,
  DropdownMenuSubContent,
  DropdownMenuSubTrigger,
} from '@/components/ui/dropdown-menu'
import { useAccountManagementHref } from '@/hooks/use-account-management-href'

interface AccountSecurityItemsProps {
  /** A hosted instance (ADR 0045). */
  managed: boolean
  localAuthEnabled: boolean
  /** Enrolled factors outlive the switch to OIDC-only. */
  twoFactorEnabled: boolean
  onChangePassword: () => void
  onTwoFactor: () => void
  onPasskeys: () => void
  onAccessTokens: () => void
  /** Open the person's own bank provider clients (ADR F0003); self-hosted only. */
  onProviderCredentials?: () => void
  onBackup: () => void
  onAccessLog: () => void
}

/**
 * The account's sign-in, data and access-log entries of a user menu.
 *
 * Self-hosted they sit flat in the menu. On a hosted instance the sign-in
 * entries and the access log go under "Security and privacy", and the
 * backup reads as the customer's own data export, followed by the link to
 * the holder's subscription when the operator set one.
 */
export function AccountSecurityItems({
  managed,
  localAuthEnabled,
  twoFactorEnabled,
  onChangePassword,
  onTwoFactor,
  onPasskeys,
  onAccessTokens,
  onProviderCredentials,
  onBackup,
  onAccessLog,
}: AccountSecurityItemsProps) {
  const { t } = useTranslation()
  // Only ever set on a hosted instance, so the self-hosted menu never has it.
  const accountManagementHref = useAccountManagementHref()

  const signIn = (
    <>
      {localAuthEnabled && (
        <DropdownMenuItem onClick={onChangePassword} className="flex items-center gap-2">
          <KeyRound size={14} />
          {t('auth.changePassword')}
        </DropdownMenuItem>
      )}
      {/* Hiding this would strand a user with a factor and no way to remove
          it, since the product has no recovery codes. */}
      {(localAuthEnabled || twoFactorEnabled) && (
        <DropdownMenuItem onClick={onTwoFactor} className="flex items-center gap-2">
          <ShieldCheck size={14} />
          {t(localAuthEnabled ? 'auth.twoFactorTitle' : 'auth.disable2fa')}
        </DropdownMenuItem>
      )}
      <DropdownMenuItem onClick={onPasskeys} className="flex items-center gap-2">
        <Fingerprint size={14} />
        {t('auth.passkeysTitle')}
      </DropdownMenuItem>
      <DropdownMenuItem onClick={onAccessTokens} className="flex items-center gap-2">
        <KeySquare size={14} />
        {t('accessTokens.title')}
      </DropdownMenuItem>
    </>
  )
  const backup = (
    <DropdownMenuItem onClick={onBackup} className="flex items-center gap-2">
      <HardDriveDownload size={14} />
      {t(managed ? 'backup.exportMyData' : 'backup.button')}
    </DropdownMenuItem>
  )
  const subscription = accountManagementHref && (
    <DropdownMenuItem asChild className="flex items-center gap-2">
      <a href={accountManagementHref} target="_blank" rel="noopener noreferrer">
        <CreditCard size={14} />
        {t('nav.mySubscription')}
      </a>
    </DropdownMenuItem>
  )
  const accessLog = (
    <DropdownMenuItem onClick={onAccessLog} className="flex items-center gap-2">
      <History size={14} />
      {t('accessLog.title')}
    </DropdownMenuItem>
  )

  // The operator sets the providers up on a hosted instance (ADR 0045).
  const providerCredentials = onProviderCredentials && (
    <DropdownMenuItem onClick={onProviderCredentials} className="flex items-center gap-2">
      <Landmark size={14} />
      {t('providerCredentials.menu')}
    </DropdownMenuItem>
  )

  if (!managed) {
    return (
      <>
        {signIn}
        {providerCredentials}
        {backup}
        {accessLog}
      </>
    )
  }

  return (
    <>
      <DropdownMenuSub>
        <DropdownMenuSubTrigger className="flex items-center gap-2">
          <LockKeyhole size={14} />
          {t('auth.securityAndPrivacy')}
        </DropdownMenuSubTrigger>
        <DropdownMenuPortal>
          <DropdownMenuSubContent className="w-56">
            {signIn}
            {accessLog}
          </DropdownMenuSubContent>
        </DropdownMenuPortal>
      </DropdownMenuSub>
      {backup}
      {subscription}
    </>
  )
}
