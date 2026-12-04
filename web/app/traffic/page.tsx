import type { Metadata } from 'next'
import { TrafficDashboard } from '@/components/prism/traffic-dashboard'

export const metadata: Metadata = { title: 'Live Traffic & Request History' }

export default async function TrafficPage({ searchParams }: { searchParams: Promise<{ run_id?: string }> }) {
  const { run_id: runId } = await searchParams
  return <TrafficDashboard runId={typeof runId === 'string' && runId ? runId : undefined} />
}
