import type { Metadata } from 'next'
import { TestingLab } from '@/components/prism/testing-lab'

export const metadata: Metadata = { title: 'Testing Lab' }

export default function TestingPage() {
  return <TestingLab />
}
