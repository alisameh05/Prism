import type { Metadata } from 'next'
import { ThreatAlertDetail } from '@/components/prism/threat-analysis'

export const metadata: Metadata = { title: 'Alert detail' }

type AlertDetailPageProps = {
  params: Promise<{ alertId: string }>
  searchParams: Promise<{ range?: string; category?: string; endpoint?: string; hourStart?: string; page?: string }>
}

export default async function AlertDetailPage({ params, searchParams }: AlertDetailPageProps) {
  const [{ alertId }, scope] = await Promise.all([params, searchParams])
  const returnParams = new URLSearchParams()
  if (scope.range === '24h' || scope.range === '7d') returnParams.set('range', scope.range)
  if (scope.category) returnParams.set('category', scope.category)
  if (scope.endpoint) returnParams.set('endpoint', scope.endpoint)
  if (scope.hourStart && Number.isFinite(Number(scope.hourStart))) returnParams.set('hourStart', scope.hourStart)
  if (scope.page && Number.isInteger(Number(scope.page)) && Number(scope.page) > 0) returnParams.set('page', scope.page)
  const returnScope = returnParams.size ? `?${returnParams.toString()}` : ''
  return <ThreatAlertDetail alertId={alertId} returnScope={returnScope} />
}
