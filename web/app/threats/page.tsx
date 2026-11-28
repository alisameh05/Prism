import type { Metadata } from 'next'
import { ThreatAnalysis } from '@/components/prism/threat-analysis'

export const metadata: Metadata = { title: 'Threat Analysis' }

export default function ThreatsPage() {
  return <ThreatAnalysis />
}
