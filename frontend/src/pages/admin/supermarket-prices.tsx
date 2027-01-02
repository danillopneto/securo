// The admin's page about supermarket prices (ADR F0072).
import { useTranslation } from 'react-i18next'
import { Link, Navigate } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'

import { LoadingNotice } from '@/components/loading-notice'
import { PageHeader } from '@/components/page-header'
import { SupermarketChoices } from '@/components/supermarket-choices'
import { SupermarketQuestions } from '@/components/supermarket-questions'
import { useFeatureFlags } from '@/hooks/use-feature-flags'
import { SUPERMARKET_ADMIN_KEY, supermarketAdminApi } from '@/lib/supermarket-admin'

export default function SupermarketPricesAdminPage() {
  const { t } = useTranslation()
  const { supermarketPricesEnabled, managedInstance, isKnown } = useFeatureFlags()
  const { data, isError } = useQuery({
    queryKey: SUPERMARKET_ADMIN_KEY, queryFn: supermarketAdminApi.get, enabled: supermarketPricesEnabled,
  })
  if (isKnown && !supermarketPricesEnabled) return <Navigate to="/admin" replace />

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <div>
        <PageHeader
          section={<Link to="/admin" className="rounded-sm hover:text-foreground hover:underline focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none">{t('nav.groupAdmin')}</Link>}
          title={t('supermarketAdmin.title')}
        />
        <p className="-mt-4 text-sm text-muted-foreground">{t('supermarketAdmin.scope')}</p>
      </div>
      {data ? (
        <>
          <SupermarketQuestions state={data} />
          <SupermarketChoices state={data} readOnly={managedInstance} />
        </>
      ) : isError ? (
        <p role="alert" className="rounded-xl border bg-card p-4 text-sm">{t('common.error')}</p>
      ) : (
        <LoadingNotice message={t('common.loading')} />
      )}
    </div>
  )
}
