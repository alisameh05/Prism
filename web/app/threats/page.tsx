import type { Metadata } from 'next'
import { ThreatAnalysis, type InitialThreatScope } from '@/components/prism/threat-analysis'
import {
  isOpaqueId,
  validRfc3339Timestamp,
  type AlertProviderFilter,
  type ThreatRangePreset,
} from '@/lib/prism/threat-service'

export const metadata: Metadata = { title: 'Threat Analysis' }

type ThreatsSearchParams = {
  range?: string | string[]
  from_ts?: string | string[]
  to_ts?: string | string[]
  provider?: string | string[]
  run_id?: string | string[]
  as_of_commit_seq?: string | string[]
  category?: string | string[]
  endpoint?: string | string[]
  include_unknown_endpoint?: string | string[]
  page?: string | string[]
}

function firstParam(value: string | string[] | undefined): string | undefined {
  return typeof value === 'string' ? value : undefined
}

export default async function ThreatsPage({ searchParams }: { searchParams: Promise<ThreatsSearchParams> }) {
  const params = await searchParams

  const rawRange = firstParam(params.range)
  const range: ThreatRangePreset | undefined =
    rawRange === '24h' || rawRange === '7d' || rawRange === '30d' ? rawRange : undefined

  let fromTs = validRfc3339Timestamp(firstParam(params.from_ts))
  let toTs = validRfc3339Timestamp(firstParam(params.to_ts))
  if (fromTs && toTs && Date.parse(fromTs) >= Date.parse(toTs)) {
    fromTs = null
    toTs = null
  }

  const rawProvider = firstParam(params.provider)
  const provider: AlertProviderFilter | undefined =
    rawProvider === 'trained' || rawProvider === 'mock' || rawProvider === 'all' ? rawProvider : undefined

  const rawRunId = firstParam(params.run_id)
  const runId = rawRunId && isOpaqueId(rawRunId) ? rawRunId : null

  const rawCutoff = firstParam(params.as_of_commit_seq)
  const parsedCutoff = rawCutoff && /^\d+$/.test(rawCutoff) ? Number(rawCutoff) : null
  const asOfCommitSeq = parsedCutoff !== null && Number.isSafeInteger(parsedCutoff) ? parsedCutoff : null

  const rawCategory = firstParam(params.category)?.trim()
  const category = rawCategory && isOpaqueId(rawCategory) ? rawCategory : undefined

  const rawEndpoint = firstParam(params.endpoint)?.trim()
  const endpoint = rawEndpoint === 'unknown'
    ? 'unknown'
    : rawEndpoint && isOpaqueId(rawEndpoint)
      ? rawEndpoint
      : undefined

  const rawIncludeUnknown = firstParam(params.include_unknown_endpoint)
  const includeUnknownEndpoint: 'true' | 'false' | null =
    endpoint === 'unknown'
      ? null
      : rawIncludeUnknown === 'true' || rawIncludeUnknown === 'false'
        ? rawIncludeUnknown
        : null

  const rawPage = firstParam(params.page)
  const parsedPage = rawPage && /^[1-9]\d*$/.test(rawPage) ? Number(rawPage) : null
  const page = parsedPage !== null && Number.isSafeInteger(parsedPage) ? parsedPage : undefined

  const initialScope: InitialThreatScope = {
    range,
    fromTs,
    toTs,
    provider,
    runId,
    asOfCommitSeq,
    category,
    endpoint,
    includeUnknownEndpoint,
    page,
  }

  return <ThreatAnalysis initialScope={initialScope} />
}
