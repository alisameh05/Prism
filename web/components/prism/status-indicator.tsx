'use client'

import {
  CircleCheck,
  CircleHelp,
  CircleX,
  Info,
  ShieldAlert,
  ShieldCheck,
  TriangleAlert,
} from 'lucide-react'
import { AnimatePresence, motion } from 'motion/react'
import type { ReactNode } from 'react'
import { Badge } from '@/components/ui/badge'
import { Empty, EmptyContent, EmptyDescription, EmptyHeader, EmptyTitle } from '@/components/ui/empty'
import { Skeleton } from '@/components/ui/skeleton'
import { Spinner } from '@/components/ui/spinner'
import { TextShimmer } from '@/components/motion-primitives/text-shimmer'
import { prismDuration, prismEase } from '@/lib/prism/motion'
import { cn } from '@/lib/utils'

export type PrismStatus = 'legitimate' | 'malicious' | 'warning' | 'information' | 'error' | 'success' | 'processing' | 'unknown'

const statusPresentation = {
  legitimate: { icon: ShieldCheck, fallback: 'Legitimate' },
  malicious: { icon: ShieldAlert, fallback: 'Malicious' },
  warning: { icon: TriangleAlert, fallback: 'Warning' },
  information: { icon: Info, fallback: 'Info' },
  error: { icon: CircleX, fallback: 'Error' },
  success: { icon: CircleCheck, fallback: 'Success' },
  processing: { icon: Spinner, fallback: 'Processing' },
  unknown: { icon: CircleHelp, fallback: 'Unclassified' },
} satisfies Record<PrismStatus, { icon: React.ComponentType<{ 'aria-hidden'?: 'true' }>; fallback: string }>

/** A status label: icon plus words, never colour alone. A change of status cross-fades once. */
export function StatusIndicator({ status, label, compact = false, className }: { status: PrismStatus; label?: string; compact?: boolean; className?: string }) {
  const { icon: Icon, fallback } = statusPresentation[status]
  const text = label ?? fallback
  return (
    <Badge variant={status} className={cn('prism-status', `status-${status}`, compact && 'is-compact', className)}>
      <AnimatePresence initial={false} mode="popLayout">
        <motion.span
          key={`${status}:${text}`}
          className="prism-status-content"
          initial={{ opacity: 0, y: 3 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0, y: -3 }}
          transition={{ duration: prismDuration.fast, ease: prismEase.out }}
        >
          <Icon aria-hidden="true" />
          <span>{text}</span>
        </motion.span>
      </AnimatePresence>
    </Badge>
  )
}

function StateFrame({ status, statusLabel, title, detail, action, role, className }: {
  status: PrismStatus
  statusLabel: string
  title?: string
  detail?: string
  action?: ReactNode
  role: 'status' | 'alert'
  className?: string
}) {
  return (
    <Empty className={cn('prism-state', className)} role={role}>
      <EmptyHeader>
        <StatusIndicator status={status} label={statusLabel} />
        {title && <EmptyTitle>{title}</EmptyTitle>}
        {detail && <EmptyDescription>{detail}</EmptyDescription>}
      </EmptyHeader>
      {action && <EmptyContent>{action}</EmptyContent>}
    </Empty>
  )
}

/** `skeletonRows` adds placeholder lines in the shape of the content that is loading (tables, tiles). */
export function LoadingState({ label = 'Loading', detail, skeletonRows = 0 }: { label?: string; detail?: string; skeletonRows?: number }) {
  return (
    <div className="prism-state prism-state-loading" role="status" aria-live="polite" aria-busy="true">
      <span className="prism-loading-label"><Spinner /><TextShimmer>{label}</TextShimmer></span>
      {detail && <p className="prism-empty-description">{detail}</p>}
      {skeletonRows > 0 && <div className="prism-loading-skeleton" aria-hidden="true">
        {Array.from({ length: skeletonRows }, (_, index) => <Skeleton key={index} className="prism-loading-skeleton-row" />)}
      </div>}
    </div>
  )
}

export function EmptyState({ title, detail, action }: { title: string; detail?: string; action?: ReactNode }) {
  return <StateFrame status="information" statusLabel="No data" title={title} detail={detail} action={action} role="status" />
}

export function ErrorState({ title = 'Something went wrong', detail, action }: { title?: string; detail?: string; action?: ReactNode }) {
  return <StateFrame status="error" statusLabel="Error" title={title} detail={detail} action={action} role="alert" className="prism-state-error" />
}

export function UnavailableState({ title, detail, action }: { title: string; detail?: string; action?: ReactNode }) {
  return <StateFrame status="unknown" statusLabel="Unavailable" title={title} detail={detail} action={action} role="status" />
}
