'use client'

import Link from 'next/link'

export function SimulationTrafficNav({ view, runId }: { view: 'stream' | 'history'; runId: string }) {
  const scope = new URLSearchParams({ run_id: runId })
  return <nav className="lab-control-row" aria-label="Run traffic views">
    <Link id="traffic-stream-link" className="lab-button" aria-current={view === 'stream' ? 'page' : undefined} href={`/traffic?view=stream&${scope}`}>Live Stream</Link>
    <Link id="traffic-history-link" className="lab-button" aria-current={view === 'history' ? 'page' : undefined} href={`/traffic?view=history&${scope}`}>Request History</Link>
  </nav>
}
