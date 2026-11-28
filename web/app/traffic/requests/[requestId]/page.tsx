import type { Metadata } from 'next'
import { TrafficRequestDetail } from '@/components/prism/traffic-dashboard'

export const metadata: Metadata = { title: 'Request detail' }

type RequestDetailPageProps = {
  params: Promise<{ requestId: string }>
  searchParams: Promise<{ fromAlert?: string; returnScope?: string }>
}

export default async function RequestDetailPage({ params, searchParams }: RequestDetailPageProps) {
  const [{ requestId }, { fromAlert, returnScope }] = await Promise.all([params, searchParams])
  return <TrafficRequestDetail requestId={requestId} fromAlertId={fromAlert} returnScope={returnScope} />
}
