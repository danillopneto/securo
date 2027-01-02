// The admin's page about supermarket prices (ADR F0072).
import { useTranslation } from 'react-i18next'
import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { ArrowLeft } from 'lucide-react'

import { LoadingNotice } from '@/components/loading-notice'
import { PageHeader } from '@/components/page-header'
import { SupermarketChoices } from '@/components/supermarket-choices'
import { SupermarketQuestions } from '@/components/supermarket-questions'
import { useFeatureFlags } from '@/hooks/use-feature-flags'
import { SUPERMARKET_ADMIN_KEY, supermarketAdminApi } from '@/lib/supermarket-admin'

export default function SupermarketPricesAdminPage() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const location = useLocation()
  const { supermarketPricesEnabled, managedInstance, isKnown } = useFeatureFlags()
  const { data, isError } = useQuery({
    queryKey: SUPERMARKET_ADMIN_KEY, queryFn: supermarketAdminApi.get, enabled: supermarketPricesEnabled,
  })
  if (isKnown && !supermarketPricesEnabled) return <Navigate to="/admin" replace />

  // Reached from the price pages and from the admin's: back to where the person
  // was, or to the admin's page when this one was opened by its address.
  const goBack = () => { if (location.key === 'default') navigate('/admin'); else navigate(-1) }

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <div>
        <button
          type="button" onClick={goBack}
          className="mb-3 inline-flex min-h-11 cursor-pointer items-center gap-1.5 rounded-sm pe-2 text-xs font-medium text-muted-foreground transition-colors hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none sm:min-h-0"
        >
          <ArrowLeft className="h-3.5 w-3.5 rtl:rotate-180" aria-hidden="true" />{t('common.back')}
        </button>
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
