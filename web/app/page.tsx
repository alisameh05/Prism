import type { Metadata } from 'next'
import { OverviewDashboard } from '@/components/prism/overview-dashboard'

export const metadata: Metadata = {
  title: 'Overview',
  description: 'Review local model readiness, observed request activity, recent alerts, and benchmark evidence in Prism.',
}

export default function OverviewPage() {
  return <OverviewDashboard />
}
