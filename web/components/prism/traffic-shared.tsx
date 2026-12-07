import { ShieldAlert, ShieldCheck } from 'lucide-react'
import type { HistoryMode, HistoryVerdict } from '@/lib/prism/request-history'

export const modeLabels: Record<HistoryMode, string> = {
  manual: 'Manual',
  simulation: 'Simulation',
  bulk: 'Bulk',
}

export function formatTrafficTimestamp(timestamp: string) {
  return new Intl.DateTimeFormat(undefined, {
    month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit', second: '2-digit',
  }).format(new Date(timestamp))
}

export function formatTrafficFullTimestamp(timestamp: string) {
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: 'medium', timeStyle: 'long',
  }).format(new Date(timestamp))
}

export function TrafficVerdictBadge({ verdict }: { verdict: HistoryVerdict }) {
  const malicious = verdict === 'malicious'
  return <span className={`traffic-verdict ${malicious ? 'is-malicious' : 'is-legitimate'}`}>
    {malicious ? <ShieldAlert aria-hidden="true" /> : <ShieldCheck aria-hidden="true" />}
    {malicious ? 'Malicious' : 'Legitimate'}
  </span>
}
