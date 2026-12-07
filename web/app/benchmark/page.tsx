import type { Metadata } from 'next'
import { BenchmarkDashboard } from '@/components/prism/benchmark-dashboard'

export const metadata: Metadata = {
  title: 'Model Benchmark',
  description: 'Compare model validation evidence, held-out test results, computational performance, and reproducible experiments in Prism.',
}

export default function BenchmarkPage() {
  return <BenchmarkDashboard />
}
