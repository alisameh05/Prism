import type { Metadata } from 'next'
import { BenchmarkDashboard } from '@/components/prism/benchmark-dashboard'
import { getBenchmarkSnapshot } from '@/lib/prism/benchmark-service'

export const metadata: Metadata = {
  title: 'Model Benchmark',
  description: 'Compare model validation evidence, held-out test results, computational performance, and reproducible experiments in Prism.',
}

export default async function BenchmarkPage() {
  const snapshot = await getBenchmarkSnapshot()
  return <BenchmarkDashboard initialSnapshot={snapshot} />
}
