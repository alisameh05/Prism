import type { Metadata } from 'next'
import { TrafficDashboard } from '@/components/prism/traffic-dashboard'
import { SimulationRunHistory } from '@/components/prism/simulation-traffic'

export const metadata: Metadata = { title: 'Live Traffic & Request History' }

export default async function TrafficPage({ searchParams }: { searchParams: Promise<{ run_id?: string | string[]; view?: string | string[]; mode?: string | string[] }> }) {
  const { run_id: runId, view, mode } = await searchParams
  if (typeof runId !== 'string' || !runId) return <TrafficDashboard />
  if (view === 'history') {
    const runMode = mode === 'bulk' ? 'bulk' : 'simulation'
    return <SimulationRunHistory key={`${runMode}:${runId}`} runId={runId} mode={runMode} />
  }
  return <TrafficDashboard runId={runId} />
}
