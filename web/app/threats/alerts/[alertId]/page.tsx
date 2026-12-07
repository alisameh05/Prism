import type { Metadata } from 'next'
import { ThreatAlertDetail } from '@/components/prism/threat-analysis'
import { sanitizeThreatReturnQuery } from '@/lib/prism/threat-service'

export const metadata: Metadata = { title: 'Alert detail' }

type AlertDetailPageProps = {
  params: Promise<{ alertId: string }>
  searchParams: Promise<Record<string, string | string[] | undefined>>
}

export default async function AlertDetailPage({ params, searchParams }: AlertDetailPageProps) {
  const [{ alertId }, scope] = await Promise.all([params, searchParams])
  const rawParams = new URLSearchParams()
  for (const [key, value] of Object.entries(scope)) {
    if (typeof value === 'string') rawParams.set(key, value)
  }
  const normalized = sanitizeThreatReturnQuery(rawParams.toString())
  const returnScope = normalized ? `?${normalized}` : ''
  return <ThreatAlertDetail alertId={alertId} returnScope={returnScope} />
}
