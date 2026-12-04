import type { Metadata } from 'next'
import { TrafficDashboard } from '@/components/prism/traffic-dashboard'
import { SimulationRunHistory } from '@/components/prism/simulation-traffic'

export const metadata: Metadata = { title: 'Live Traffic & Request History' }

export default async function TrafficPage({ searchParams }: { searchParams: Promise<{ run_id?: string | string[]; view?: string | string[] }> }) {
  const { run_id: runId, view } = await searchParams
  if (typeof runId !== 'string' || !runId) return <TrafficDashboard />
  if (view === 'history') {
    return <SimulationRunHistory key={runId} runId={runId} />
  }
  return <TrafficDashboard runId={runId} />
}
