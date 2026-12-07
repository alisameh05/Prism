import type { Metadata } from 'next'
import type { InitialHistoryScope, HistoryRangePreset } from '@/components/prism/request-history-panel'
import { TrafficDashboard } from '@/components/prism/traffic-dashboard'
import { modelFamilies, type ModelId } from '@/lib/prism/model-discovery'
import {
  isOpaqueId, type HistoryMode, type HistoryProviderFilter,
  type HistorySortBy, type HistorySortOrder, type HistoryVerdict,
} from '@/lib/prism/request-history'

export const metadata: Metadata = { title: 'Live Traffic & Request History' }

type TrafficSearchParams = {
  run_id?: string | string[]
  view?: string | string[]
  range?: string | string[]
  from_ts?: string | string[]
  to_ts?: string | string[]
  provider?: string | string[]
  mode?: string | string[]
  model_id?: string | string[]
  verdict?: string | string[]
  category?: string | string[]
  sort_by?: string | string[]
  sort_order?: string | string[]
  page?: string | string[]
  as_of_commit_seq?: string | string[]
}

function firstParam(value: string | string[] | undefined): string | undefined {
  return typeof value === 'string' ? value : undefined
}

function validTimestamp(value: string | undefined): string | null {
  if (!value) return null
  const pattern = /^[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt][0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,3})?(?:[Zz]|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])$/
  if (!pattern.test(value)) return null
  return Number.isNaN(Date.parse(value)) ? null : value
}

export default async function TrafficPage({ searchParams }: { searchParams: Promise<TrafficSearchParams> }) {
  const params = await searchParams
  const rawRunId = firstParam(params.run_id)
  const runId = rawRunId ? rawRunId : undefined
  const rawView = firstParam(params.view)
  const initialView = runId
    ? (rawView === 'history' ? 'history' : 'stream')
    : (rawView === 'stream' ? 'stream' : 'history')

  const rawRange = firstParam(params.range)
  const range: HistoryRangePreset | undefined = rawRange === '24h' || rawRange === '7d' || rawRange === '30d' ? rawRange : undefined
  let fromTs = validTimestamp(firstParam(params.from_ts))
  let toTs = validTimestamp(firstParam(params.to_ts))
  if (fromTs && toTs && Date.parse(fromTs) >= Date.parse(toTs)) {
    fromTs = null
    toTs = null
  }

  const rawProvider = firstParam(params.provider)
  const provider: HistoryProviderFilter | undefined = rawProvider === 'trained' || rawProvider === 'mock' || rawProvider === 'all' ? rawProvider : undefined

  const rawMode = firstParam(params.mode)
  const mode: HistoryMode | undefined = rawMode === 'manual' || rawMode === 'simulation' || rawMode === 'bulk' ? rawMode : undefined

  const rawModel = firstParam(params.model_id)
  const modelId = modelFamilies.some((family) => family.id === rawModel) ? (rawModel as ModelId) : undefined

  const rawVerdict = firstParam(params.verdict)
  const verdict: HistoryVerdict | undefined = rawVerdict === 'normal' || rawVerdict === 'malicious' ? rawVerdict : undefined

  const rawCategory = firstParam(params.category)?.trim()
  const category = rawCategory && isOpaqueId(rawCategory) ? rawCategory : undefined

  const rawSortBy = firstParam(params.sort_by)
  const sortBy: HistorySortBy | undefined = rawSortBy === 'timestamp' || rawSortBy === 'confidence' || rawSortBy === 'inference_time_ms' ? rawSortBy : undefined

  const rawSortOrder = firstParam(params.sort_order)
  const sortOrder: HistorySortOrder | undefined = rawSortOrder === 'asc' || rawSortOrder === 'desc' ? rawSortOrder : undefined

  const rawPage = firstParam(params.page)
  const parsedPage = rawPage && /^[1-9]\d*$/.test(rawPage) ? Number(rawPage) : null
  const page = parsedPage !== null && Number.isSafeInteger(parsedPage) ? parsedPage : undefined

  const rawCutoff = firstParam(params.as_of_commit_seq)
  const parsedCutoff = rawCutoff && /^\d+$/.test(rawCutoff) ? Number(rawCutoff) : null
  const asOfCommitSeq = parsedCutoff !== null && Number.isSafeInteger(parsedCutoff) ? parsedCutoff : null

  const initialScope: InitialHistoryScope = {
    range,
    fromTs,
    toTs,
    provider,
    mode,
    modelId,
    verdict,
    category,
    sortBy,
    sortOrder,
    page,
    asOfCommitSeq,
  }

  return <TrafficDashboard
    key={`${runId ?? 'all'}:${initialView}:${mode ?? 'any'}`}
    runId={runId}
    initialView={initialView}
    initialScope={initialScope}
  />
}
