import {
  CircleCheck,
  CircleHelp,
  CircleX,
  Info,
  LoaderCircle,
  ShieldAlert,
  ShieldCheck,
  TriangleAlert,
} from 'lucide-react'
import type { ReactNode } from 'react'
import { cn } from '@/lib/utils'

export type PrismStatus = 'legitimate' | 'malicious' | 'warning' | 'information' | 'error' | 'success' | 'processing' | 'unknown'

const statusPresentation = {
  legitimate: { icon: ShieldCheck, fallback: 'Legitimate' },
  malicious: { icon: ShieldAlert, fallback: 'Malicious' },
  warning: { icon: TriangleAlert, fallback: 'Warning' },
  information: { icon: Info, fallback: 'Info' },
  error: { icon: CircleX, fallback: 'Error' },
  success: { icon: CircleCheck, fallback: 'Success' },
  processing: { icon: LoaderCircle, fallback: 'Processing' },
  unknown: { icon: CircleHelp, fallback: 'Unclassified' },
} satisfies Record<PrismStatus, { icon: typeof Info; fallback: string }>

export function StatusIndicator({ status, label, compact = false, className }: { status: PrismStatus; label?: string; compact?: boolean; className?: string }) {
  const { icon: Icon, fallback } = statusPresentation[status]
  return <span className={cn('prism-status', `status-${status}`, compact && 'is-compact', className)}>
    <Icon aria-hidden="true" className={status === 'processing' ? 'status-spinner' : undefined} />
    <span>{label ?? fallback}</span>
  </span>
}

export function LoadingState({ label = 'Loading', detail }: { label?: string; detail?: string }) {
  return <div className="prism-state" role="status" aria-live="polite" aria-busy="true">
    <StatusIndicator status="processing" label={label} />
    {detail && <p>{detail}</p>}
  </div>
}

export function EmptyState({ title, detail, action }: { title: string; detail?: string; action?: ReactNode }) {
  return <div className="prism-state" role="status">
    <StatusIndicator status="information" label="No data" />
    <h2>{title}</h2>
    {detail && <p>{detail}</p>}
    {action}
  </div>
}

export function ErrorState({ title = 'Something went wrong', detail, action }: { title?: string; detail?: string; action?: ReactNode }) {
  return <div className="prism-state prism-state-error" role="alert">
    <StatusIndicator status="error" label="Error" />
    <h2>{title}</h2>
    {detail && <p>{detail}</p>}
    {action}
  </div>
}

export function UnavailableState({ title, detail, action }: { title: string; detail?: string; action?: ReactNode }) {
  return <div className="prism-state" role="status">
    <StatusIndicator status="unknown" label="Unavailable" />
    <h2>{title}</h2>
    {detail && <p>{detail}</p>}
    {action}
  </div>
}
