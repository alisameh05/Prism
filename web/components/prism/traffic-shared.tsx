'use client'

import { useState, type ReactNode } from 'react'
import Link from 'next/link'
import { AnimatePresence, motion } from 'motion/react'
import { ArrowDown, ArrowUp, ArrowUpDown, ChevronRight } from 'lucide-react'
import { StatusIndicator } from '@/components/prism/status-indicator'
import { Badge } from '@/components/ui/badge'
import { Tooltip, TooltipPopup, TooltipTrigger } from '@/components/ui/tooltip'
import { modelFamilies, type ModelId } from '@/lib/prism/model-discovery'
import { modelIdentity, shortRevision } from '@/lib/prism/model-identity'
import { prismSpring } from '@/lib/prism/motion'
import type { HistoryMode, HistorySortBy, HistorySortOrder, HistoryVerdict } from '@/lib/prism/request-history'
import { cn } from '@/lib/utils'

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

/** The time of day only, for compact rows; the date and zone stay in the title. */
function formatTrafficClock(timestamp: string) {
  return new Intl.DateTimeFormat(undefined, { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false }).format(new Date(timestamp))
}

function formatTrafficDay(timestamp: string) {
  return new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric' }).format(new Date(timestamp))
}

/** A saved verdict: the shared status label, so verdicts read the same on every page. */
export function TrafficVerdictBadge({ verdict, compact = false }: { verdict: HistoryVerdict; compact?: boolean }) {
  return verdict === 'malicious'
    ? <StatusIndicator status="malicious" label="Malicious" compact={compact} />
    : <StatusIndicator status="legitimate" label="Legitimate" compact={compact} />
}

export function modelLabel(modelId: string | null | undefined) {
  return modelFamilies.find((family) => family.id === modelId)?.label ?? modelId ?? 'Unknown model'
}

/** The model's band and short code (LR / DT / ANN). Name and revision live in the tooltip and screen-reader text. */
export function ModelMark({ modelId, name, version, source, children }: {
  modelId: ModelId | string | null | undefined
  name?: string
  version?: string | null
  source?: 'trained' | 'mock' | null
  children?: ReactNode
}) {
  const identity = modelId && modelId in modelIdentity ? modelIdentity[modelId as ModelId] : null
  const fullName = name ?? modelLabel(modelId)
  const provenance = source === 'mock' ? 'Development mock' : source === 'trained' ? 'Trained' : null
  return <Tooltip>
    <TooltipTrigger render={<span className="tr-model-mark" />}>
      <span className="tr-model-band" style={identity ? { background: identity.band } : undefined} aria-hidden="true" />
      <span className="tr-model-code" aria-hidden="true">{identity?.code ?? fullName}</span>
      <span className="sr-only">{fullName}{version ? `, revision ${version}` : ''}{provenance ? `, ${provenance}` : ''}</span>
      {children}
    </TooltipTrigger>
    <TooltipPopup side="top" className="tr-model-tooltip">
      <strong>{fullName}</strong>
      {version && <span className="tr-mono" title={version}>{shortRevision(version)}</span>}
      {provenance && <span>{provenance}</span>}
    </TooltipPopup>
  </Tooltip>
}

export function MockTag() {
  return <Badge variant="mock" size="sm" className="tr-mock-tag">Mock</Badge>
}

export type TrafficRow = {
  id: string
  href: string
  timestamp: string
  method: string
  endpoint: string
  verdict: HistoryVerdict
  category: string | null
  confidence: number
  inferenceMs: number
  mode: HistoryMode
  modelId: string | null
  modelName: string
  modelVersion: string | null
  source: 'trained' | 'mock'
}

type SortControl = {
  by: HistorySortBy
  order: HistorySortOrder
  onSort: (key: HistorySortBy) => void
}

function SortHeader({ label, sortKey, sort, className }: { label: string; sortKey: HistorySortBy; sort?: SortControl; className?: string }) {
  if (!sort) return <th scope="col" className={className}>{label}</th>
  const active = sort.by === sortKey
  const direction = active ? (sort.order === 'asc' ? 'ascending' : 'descending') : 'not sorted'
  return <th scope="col" className={className} aria-sort={active ? direction as 'ascending' | 'descending' : undefined}>
    <button type="button" className={cn('tr-sort', active && 'is-active')} aria-label={`Sort by ${label}, ${direction}`} aria-pressed={active} onClick={() => sort.onSort(sortKey)}>
      {label}
      {active ? (sort.order === 'asc' ? <ArrowUp aria-hidden="true" /> : <ArrowDown aria-hidden="true" />) : <ArrowUpDown aria-hidden="true" className="tr-sort-idle" />}
    </button>
  </th>
}

function RequestCell({ row }: { row: TrafficRow }) {
  const method = row.method === 'UNKNOWN' ? 'Unknown' : row.method
  const endpoint = row.endpoint || 'Unknown endpoint'
  return <Link className="tr-row-link" href={row.href} aria-label={`View request ${row.id}, ${method} ${endpoint}`}>
    <span className="tr-method">{method}</span>
    <span className="tr-endpoint" title={endpoint}>{endpoint}</span>
  </Link>
}

function TimeCell({ row }: { row: TrafficRow }) {
  const full = formatTrafficFullTimestamp(row.timestamp)
  return <time className="tr-time" dateTime={row.timestamp} title={full} aria-label={full}>
    <span className="tr-day">{formatTrafficDay(row.timestamp)}</span> {formatTrafficClock(row.timestamp)}
  </time>
}

function ModelCell({ row }: { row: TrafficRow }) {
  return <span className="tr-model-cell">
    <ModelMark modelId={row.modelId} name={row.modelName} version={row.modelVersion} source={row.source} />
    <span className="tr-mode">{modeLabels[row.mode]}</span>
    {row.source === 'mock' && <MockTag />}
  </span>
}

function rowCells(row: TrafficRow) {
  const confidence = `${(row.confidence * 100).toFixed(1)}%`
  const duration = <>{row.inferenceMs.toFixed(3)}<span className="tr-unit"> ms</span></>
  return <>
    <td><TimeCell row={row} /></td>
    <td className="tr-request-cell"><RequestCell row={row} /></td>
    <td><span className="tr-verdict-cell"><TrafficVerdictBadge verdict={row.verdict} compact />{row.category && <span className="tr-category">{row.category}</span>}</span></td>
    <td className="numeric">{confidence}</td>
    <td className="numeric">{duration}</td>
    <td><ModelCell row={row} /></td>
    <td className="tr-go" aria-hidden="true"><ChevronRight /></td>
  </>
}

function headerCells(sort?: SortControl) {
  const time = <SortHeader key="time" label="Time" sortKey="timestamp" sort={sort} />
  const request = <th key="request" scope="col">Request</th>
  const verdict = <th key="verdict" scope="col">Verdict</th>
  const confidence = <SortHeader key="confidence" label="Confidence" sortKey="confidence" sort={sort} className="numeric" />
  const duration = <SortHeader key="duration" label="Inference" sortKey="inference_time_ms" sort={sort} className="numeric" />
  const model = <th key="model" scope="col">Model · mode</th>
  const go = <th key="go" scope="col" className="tr-go"><span className="sr-only">Open</span></th>
  return [time, request, verdict, confidence, duration, model, go]
}

/**
 * The request table used by Request History and the Live Stream. One line per saved prediction;
 * the endpoint is the row's link and its hit area covers the whole row. With `trackArrivals`,
 * only rows that appear after the first render slide in and take the arrival highlight.
 */
export function TrafficTable({ rows, caption, sort, trackArrivals = false, label = 'Scrollable request records' }: {
  rows: TrafficRow[]
  caption: string
  sort?: SortControl
  trackArrivals?: boolean
  label?: string
}) {
  const [seenIds] = useState(() => new Set(rows.map((row) => row.id)))
  return <div className="tr-table-scroll" tabIndex={0} role="region" aria-label={label}>
    <table className="prism-table tr-table">
      <caption className="sr-only">{caption}</caption>
      <thead><tr>{headerCells(sort)}</tr></thead>
      <tbody>
        {trackArrivals
          ? <AnimatePresence initial={false}>
            {rows.map((row) => {
              const arrived = !seenIds.has(row.id)
              return <motion.tr
                key={row.id}
                data-verdict={row.verdict}
                data-arrival={arrived ? '' : undefined}
                initial={{ opacity: 0, y: -8 }}
                animate={{ opacity: 1, y: 0 }}
                transition={prismSpring.arrive}
              >{rowCells(row)}</motion.tr>
            })}
          </AnimatePresence>
          : rows.map((row) => <tr key={row.id} data-verdict={row.verdict}>{rowCells(row)}</tr>)}
      </tbody>
    </table>
  </div>
}
