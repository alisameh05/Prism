import type { Metadata } from 'next'
import { OverviewDashboard } from '@/components/prism/overview-dashboard'
import { getOverviewSnapshot } from '@/lib/prism/overview-service'

export const metadata: Metadata = {
  title: 'Overview',
  description: 'Review local model readiness, observed request activity, recent alerts, and benchmark evidence in Prism.',
}

export default async function OverviewPage() {
  const snapshot = await getOverviewSnapshot()
  return <OverviewDashboard initialSnapshot={snapshot} />
}
