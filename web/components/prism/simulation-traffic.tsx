'use client'

import Link from 'next/link'
import { LayoutGroup, motion } from 'motion/react'
import { Clock3, Radio } from 'lucide-react'
import { prismSpring } from '@/lib/prism/motion'
import { cn } from '@/lib/utils'

/** Run-scoped views as links styled like the page tabs (each view is its own URL). */
export function SimulationTrafficNav({ view, runId }: { view: 'stream' | 'history'; runId: string }) {
  const scope = new URLSearchParams({ run_id: runId })
  const links = [
    { id: 'traffic-stream-link', key: 'stream', label: 'Live Stream', icon: Radio, href: `/traffic?view=stream&${scope}` },
    { id: 'traffic-history-link', key: 'history', label: 'Request History', icon: Clock3, href: `/traffic?view=history&${scope}` },
  ] as const
  return <LayoutGroup id="run-traffic-views">
    <nav className="prism-tabs tr-tabs" aria-label="Run traffic views">
      {links.map(({ id, key, label, icon: Icon, href }) => {
        const current = view === key
        return <Link key={key} id={id} href={href} className={cn('prism-tab', current && 'is-selected')} aria-current={current ? 'page' : undefined}>
          <Icon aria-hidden="true" />{label}
          {current && <motion.span layoutId="run-traffic-indicator" className="prism-tab-indicator" transition={prismSpring.glide} aria-hidden="true" />}
        </Link>
      })}
    </nav>
  </LayoutGroup>
}
