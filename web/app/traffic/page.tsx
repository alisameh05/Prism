import type { Metadata } from 'next'
import { TrafficDashboard } from '@/components/prism/traffic-dashboard'
import { SimulationTraffic } from '@/components/prism/simulation-traffic'

export const metadata: Metadata = { title: 'Live Traffic & Request History' }

export default async function TrafficPage({ searchParams }: { searchParams: Promise<{ run_id?: string; view?: string }> }) {
  const { run_id: runId, view } = await searchParams
  if (typeof runId === 'string' && (view === 'stream' || view === 'history')) {
    return <SimulationTraffic key={`${view}:${runId}`} view={view} runId={runId} />
  }
  return <TrafficDashboard />
}
