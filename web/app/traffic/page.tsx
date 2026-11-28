import type { Metadata } from 'next'
import { TrafficDashboard } from '@/components/prism/traffic-dashboard'

export const metadata: Metadata = { title: 'Live Traffic & Request History' }

export default function TrafficPage() {
  return <TrafficDashboard />
}
