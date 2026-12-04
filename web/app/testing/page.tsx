import type { Metadata } from 'next'
import { Suspense } from 'react'
import { TestingLab } from '@/components/prism/testing-lab'

export const metadata: Metadata = { title: 'Testing Lab' }

export default function TestingPage() {
  return <Suspense fallback={<div className="page-stack"><h1>Testing Lab</h1><p role="status">Loading analysis controls…</p></div>}><TestingLab /></Suspense>
}
