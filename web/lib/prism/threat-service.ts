import type { ModelId } from './model-discovery'
import type { HistoryMode, SavedRequestSummary } from './request-history'

export const defaultAlertPageSize = 25
const opaqueIdPattern = /^[A-Za-z0-9_-]+$/
const rfc3339TimestampPattern =
  /^[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt][0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,3})?(?:[Zz]|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])$/

export function isOpaqueId(value: unknown): value is string {
  return typeof value === 'string' && opaqueIdPattern.test(value)
}

export function validRfc3339Timestamp(value: string | undefined | null): string | null {
  if (!value || !rfc3339TimestampPattern.test(value)) return null
  return Number.isNaN(Date.parse(value)) ? null : value
}

function isSavedRequestSummary(value: unknown): value is SavedRequestSummary {
  const row = value as SavedRequestSummary | null
  return Boolean(
    row &&
    typeof row === 'object' &&
    isOpaqueId(row.request_id) &&
    typeof row.analyzed_at === 'string' &&
    typeof row.method === 'string' &&
    (row.endpoint === null || typeof row.endpoint === 'string') &&
    (row.mode === 'manual' || row.mode === 'simulation' || row.mode === 'bulk') &&
    typeof row.model_id === 'string' &&
    typeof row.model_name === 'string' &&
    typeof row.model_version === 'string' &&
    (row.source === 'trained' || row.source === 'mock') &&
    (row.verdict === 'normal' || row.verdict === 'malicious') &&
    typeof row.class_id === 'string' &&
    (row.class_label === null || typeof row.class_label === 'string') &&
    Number.isFinite(row.confidence) &&
    Number.isFinite(row.inference_time_ms) &&
    (row.run_id === null || isOpaqueId(row.run_id)),
  )
}

export type AlertProvider = 'trained' | 'mock' | 'all'
export type AlertProviderFilter = 'auto' | AlertProvider
export type ThreatRangePreset = 'all' | '24h' | '7d' | '30d' | 'custom'

export type AlertQueryFilter = {
  provider: AlertProvider
  as_of_commit_seq: number
  from_ts?: string
  to_ts?: string
  run_id?: string
  category?: string
  endpoint?: string
  include_unknown_endpoint?: 'true' | 'false'
}

export type ThreatCategoryBucket = {
  category: string
  category_label: string | null
  count: number
  alert_filter: AlertQueryFilter
}

export type ThreatEndpointBucket = {
  endpoint: string
  endpoint_filter: string
  count: number
  alert_filter: AlertQueryFilter
}

export type ThreatTimelineBin = {
  from_ts: string
  to_ts: string | null
  count: number
  alert_filter: AlertQueryFilter
}

export type ThreatTimeline = {
  from_ts: string | null
  to_ts: string | null
  interval_minutes: number | null
  zone: 'UTC'
  bins: ThreatTimelineBin[]
}

export type ThreatSummaryScope = {
  from_ts: string | null
  to_ts: string | null
  provider: AlertProvider
  run_id: string | null
  category: string | null
  endpoint: string | null
  include_unknown_endpoint: boolean | null
}

export type ThreatSummary = {
  scope: ThreatSummaryScope
  as_of_commit_seq: number
  read_at: string
  has_saved_traffic: boolean
  alert_filter: AlertQueryFilter
  total_alerts: number
  distinct_categories: number
  unknown_endpoint_count: number
  unknown_endpoint_filter: AlertQueryFilter | null
  categories: ThreatCategoryBucket[]
  known_endpoints: ThreatEndpointBucket[]
  timeline: ThreatTimeline
}

export type SavedAlertSummary = {
  alert_id: string
  request_id: string
  category: string
  category_label: string | null
  analyzed_at: string
  endpoint: string | null
  confidence: number
  mode: HistoryMode
  model_id: ModelId
  model_version: string
  source: 'trained' | 'mock'
  run_id: string | null
}

export type SavedAlertsPage = {
  rows: SavedAlertSummary[]
  matching_count: number
  page: number
  page_size: number
  total_pages: number
  scope: {
    from_ts: string | null
    to_ts: string | null
    provider: AlertProvider
    run_id: string | null
  }
  as_of_commit_seq: number
}

export type SavedAlertDetail = {
  summary: SavedAlertSummary
  request: SavedRequestSummary | null
  request_availability: 'available' | 'unavailable'
}

export type ThreatScopeState = {
  fromTs: string | null
  toTs: string | null
  provider: AlertProviderFilter
  runId: string | null
  asOfCommitSeq: number | null
  category: string
  endpoint: string
  includeUnknownEndpoint: 'true' | 'false' | null
}

export type ThreatQueryParams = {
  fromTs?: string | null
  toTs?: string | null
  provider?: AlertProviderFilter | null
  runId?: string | null
  asOfCommitSeq?: number | null
  category?: string | null
  endpoint?: string | null
  includeUnknownEndpoint?: 'true' | 'false' | null
  page?: number | null
  pageSize?: number | null
}

export type ThreatReturnScopeInput = ThreatQueryParams & {
  range?: ThreatRangePreset
}

export const allowedThreatReturnKeys = new Set([
  'range',
  'from_ts',
  'to_ts',
  'provider',
  'run_id',
  'as_of_commit_seq',
  'category',
  'endpoint',
  'include_unknown_endpoint',
  'page',
])

export class ThreatApiError extends Error {
  readonly status: number
  readonly code: string

  constructor(status: number, code: string, message: string) {
    super(message)
    this.status = status
    this.code = code
  }
}

export function filterToScopeState(filter: AlertQueryFilter): ThreatScopeState {
  const endpoint = filter.endpoint ?? 'all'
  return {
    fromTs: filter.from_ts ?? null,
    toTs: filter.to_ts ?? null,
    provider: filter.provider,
    runId: filter.run_id ?? null,
    asOfCommitSeq: filter.as_of_commit_seq,
    category: filter.category ?? 'all',
    endpoint,
    includeUnknownEndpoint: endpoint === 'unknown' ? null : (filter.include_unknown_endpoint ?? null),
  }
}

function buildScopeSearchParams(params: ThreatQueryParams, includePaging: boolean): URLSearchParams {
  const query = new URLSearchParams()
  if (params.fromTs) query.set('from_ts', params.fromTs)
  if (params.toTs) query.set('to_ts', params.toTs)
  if (params.provider && params.provider !== 'auto') query.set('provider', params.provider)
  if (params.runId && isOpaqueId(params.runId)) query.set('run_id', params.runId)
  if (params.asOfCommitSeq !== undefined && params.asOfCommitSeq !== null && Number.isSafeInteger(params.asOfCommitSeq) && params.asOfCommitSeq >= 0) {
    query.set('as_of_commit_seq', String(params.asOfCommitSeq))
  }
  const category = params.category?.trim()
  if (category && category !== 'all') query.set('category', category)

  const endpoint = params.endpoint?.trim()
  if (endpoint && endpoint !== 'all') {
    if (endpoint === 'unknown') {
      query.set('endpoint', 'unknown')
    } else if (isOpaqueId(endpoint)) {
      query.set('endpoint', endpoint)
      if (params.includeUnknownEndpoint) {
        query.set('include_unknown_endpoint', params.includeUnknownEndpoint)
      }
    }
  } else if (params.includeUnknownEndpoint) {
    query.set('include_unknown_endpoint', params.includeUnknownEndpoint)
  }

  if (includePaging) {
    if (params.page !== undefined && params.page !== null && Number.isSafeInteger(params.page) && params.page >= 1) {
      query.set('page', String(params.page))
    }
    if (params.pageSize !== undefined && params.pageSize !== null && Number.isSafeInteger(params.pageSize) && params.pageSize >= 1) {
      query.set('page_size', String(params.pageSize))
    }
  }
  return query
}

export function buildThreatQueryString(params: ThreatQueryParams): string {
  const query = buildScopeSearchParams(params, true)
  const serialized = query.toString()
  return serialized ? `?${serialized}` : ''
}

export function buildThreatReturnScope(scope: ThreatReturnScopeInput): string {
  const keepBounds = scope.range !== 'all' || Boolean(scope.fromTs || scope.toTs)
  const query = buildScopeSearchParams({
    fromTs: keepBounds ? scope.fromTs : null,
    toTs: keepBounds ? scope.toTs : null,
    provider: scope.provider,
    runId: scope.runId,
    asOfCommitSeq: scope.asOfCommitSeq,
    category: scope.category,
    endpoint: scope.endpoint,
    includeUnknownEndpoint: scope.includeUnknownEndpoint,
  }, false)
  if (scope.range && scope.range !== 'all' && scope.range !== 'custom') {
    query.set('range', scope.range)
  }
  if (scope.page !== undefined && scope.page !== null && Number.isSafeInteger(scope.page) && scope.page > 1) {
    query.set('page', String(scope.page))
  }
  const serialized = sanitizeThreatReturnQuery(query.toString())
  return serialized ? `?${serialized}` : ''
}

export function sanitizeThreatReturnQuery(raw: string | undefined): string {
  if (!raw) return ''
  const parsed = new URLSearchParams(raw.replace(/^\?/, ''))
  const filtered = new URLSearchParams()

  const rawRange = parsed.get('range')
  if (rawRange === '24h' || rawRange === '7d' || rawRange === '30d') {
    filtered.set('range', rawRange)
  }

  let fromTs = validRfc3339Timestamp(parsed.get('from_ts'))
  let toTs = validRfc3339Timestamp(parsed.get('to_ts'))
  if (fromTs && toTs && Date.parse(fromTs) >= Date.parse(toTs)) {
    fromTs = null
    toTs = null
  }
  if (fromTs) filtered.set('from_ts', fromTs)
  if (toTs) filtered.set('to_ts', toTs)

  const rawProvider = parsed.get('provider')
  if (rawProvider === 'trained' || rawProvider === 'mock' || rawProvider === 'all') {
    filtered.set('provider', rawProvider)
  }

  const rawRunId = parsed.get('run_id')
  if (isOpaqueId(rawRunId)) {
    filtered.set('run_id', rawRunId)
  }

  const rawCutoff = parsed.get('as_of_commit_seq')
  if (rawCutoff && /^\d+$/.test(rawCutoff) && Number.isSafeInteger(Number(rawCutoff))) {
    filtered.set('as_of_commit_seq', rawCutoff)
  }

  const rawCategory = parsed.get('category')?.trim()
  if (rawCategory && isOpaqueId(rawCategory)) {
    filtered.set('category', rawCategory)
  }

  const rawEndpoint = parsed.get('endpoint')?.trim()
  if (rawEndpoint === 'unknown' || isOpaqueId(rawEndpoint)) {
    filtered.set('endpoint', rawEndpoint)
  }

  const rawIncludeUnknown = parsed.get('include_unknown_endpoint')
  if (
    filtered.get('endpoint') !== 'unknown' &&
    (rawIncludeUnknown === 'true' || rawIncludeUnknown === 'false')
  ) {
    filtered.set('include_unknown_endpoint', rawIncludeUnknown)
  }

  const rawPage = parsed.get('page')
  if (rawPage && /^[1-9]\d*$/.test(rawPage) && Number.isSafeInteger(Number(rawPage)) && Number(rawPage) > 1) {
    filtered.set('page', rawPage)
  }

  return filtered.toString()
}

export function buildAlertDetailHref(alertId: string, returnScope = ''): string {
  const normalized = sanitizeThreatReturnQuery(returnScope)
  return `/threats/alerts/${encodeURIComponent(alertId)}${normalized ? `?${normalized}` : ''}`
}

export function buildRequestFromAlertHref(requestId: string, alertId: string, returnScope = ''): string {
  const query = new URLSearchParams({ fromAlert: alertId })
  const normalized = sanitizeThreatReturnQuery(returnScope)
  if (normalized) query.set('returnScope', normalized)
  return `/traffic/requests/${encodeURIComponent(requestId)}?${query.toString()}`
}

function isObject(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value)
}

function isProvider(value: unknown): value is AlertProvider {
  return value === 'trained' || value === 'mock' || value === 'all'
}

function isAlertFilter(value: unknown): value is AlertQueryFilter {
  if (!isObject(value)) return false
  return (
    isProvider(value.provider) &&
    typeof value.as_of_commit_seq === 'number' &&
    Number.isSafeInteger(value.as_of_commit_seq) &&
    value.as_of_commit_seq >= 0 &&
    (value.from_ts === undefined || typeof value.from_ts === 'string') &&
    (value.to_ts === undefined || typeof value.to_ts === 'string') &&
    (value.run_id === undefined || isOpaqueId(value.run_id)) &&
    (value.category === undefined || typeof value.category === 'string') &&
    (value.endpoint === undefined || (value.endpoint === 'unknown' || isOpaqueId(value.endpoint))) &&
    (value.include_unknown_endpoint === undefined || value.include_unknown_endpoint === 'true' || value.include_unknown_endpoint === 'false')
  )
}

export function isSavedAlertSummary(value: unknown): value is SavedAlertSummary {
  const row = value as SavedAlertSummary | null
  return Boolean(
    row &&
    typeof row === 'object' &&
    isOpaqueId(row.alert_id) &&
    isOpaqueId(row.request_id) &&
    typeof row.category === 'string' &&
    (row.category_label === null || typeof row.category_label === 'string') &&
    typeof row.analyzed_at === 'string' &&
    (row.endpoint === null || typeof row.endpoint === 'string') &&
    Number.isFinite(row.confidence) &&
    (row.mode === 'manual' || row.mode === 'simulation' || row.mode === 'bulk') &&
    typeof row.model_id === 'string' &&
    typeof row.model_version === 'string' &&
    (row.source === 'trained' || row.source === 'mock') &&
    (row.run_id === null || isOpaqueId(row.run_id)),
  )
}

function parseThreatSummary(payload: unknown): ThreatSummary {
  if (!isObject(payload)) {
    throw new ThreatApiError(0, 'INVALID_RESPONSE', 'Threat summary could not be read. Try again.')
  }
  const scope = payload.scope
  const timeline = payload.timeline
  const validScope =
    isObject(scope) &&
    (scope.from_ts === null || typeof scope.from_ts === 'string') &&
    (scope.to_ts === null || typeof scope.to_ts === 'string') &&
    isProvider(scope.provider) &&
    (scope.run_id === null || isOpaqueId(scope.run_id)) &&
    (scope.category === null || typeof scope.category === 'string') &&
    (scope.endpoint === null || typeof scope.endpoint === 'string') &&
    (scope.include_unknown_endpoint === null || typeof scope.include_unknown_endpoint === 'boolean')

  const validTimeline =
    isObject(timeline) &&
    (timeline.from_ts === null || typeof timeline.from_ts === 'string') &&
    (timeline.to_ts === null || typeof timeline.to_ts === 'string') &&
    (timeline.interval_minutes === null || (typeof timeline.interval_minutes === 'number' && Number.isInteger(timeline.interval_minutes) && timeline.interval_minutes >= 1)) &&
    timeline.zone === 'UTC' &&
    Array.isArray(timeline.bins) &&
    timeline.bins.every((bin) =>
      isObject(bin) &&
      typeof bin.from_ts === 'string' &&
      (bin.to_ts === null || typeof bin.to_ts === 'string') &&
      typeof bin.count === 'number' &&
      Number.isInteger(bin.count) &&
      bin.count >= 0 &&
      isAlertFilter(bin.alert_filter),
    )

  const validCategories =
    Array.isArray(payload.categories) &&
    payload.categories.every((entry) =>
      isObject(entry) &&
      typeof entry.category === 'string' &&
      (entry.category_label === null || typeof entry.category_label === 'string') &&
      typeof entry.count === 'number' &&
      Number.isInteger(entry.count) &&
      entry.count >= 0 &&
      isAlertFilter(entry.alert_filter),
    )

  const validEndpoints =
    Array.isArray(payload.known_endpoints) &&
    payload.known_endpoints.every((entry) =>
      isObject(entry) &&
      typeof entry.endpoint === 'string' &&
      isOpaqueId(entry.endpoint_filter) &&
      typeof entry.count === 'number' &&
      Number.isInteger(entry.count) &&
      entry.count >= 0 &&
      isAlertFilter(entry.alert_filter),
    )

  if (
    !validScope ||
    !validTimeline ||
    !validCategories ||
    !validEndpoints ||
    typeof payload.as_of_commit_seq !== 'number' ||
    !Number.isSafeInteger(payload.as_of_commit_seq) ||
    payload.as_of_commit_seq < 0 ||
    typeof payload.read_at !== 'string' ||
    typeof payload.has_saved_traffic !== 'boolean' ||
    !isAlertFilter(payload.alert_filter) ||
    typeof payload.total_alerts !== 'number' ||
    !Number.isInteger(payload.total_alerts) ||
    payload.total_alerts < 0 ||
    typeof payload.distinct_categories !== 'number' ||
    !Number.isInteger(payload.distinct_categories) ||
    payload.distinct_categories < 0 ||
    typeof payload.unknown_endpoint_count !== 'number' ||
    !Number.isInteger(payload.unknown_endpoint_count) ||
    payload.unknown_endpoint_count < 0 ||
    (payload.unknown_endpoint_filter !== null && !isAlertFilter(payload.unknown_endpoint_filter))
  ) {
    throw new ThreatApiError(0, 'INVALID_RESPONSE', 'Threat summary could not be read. Try again.')
  }

  return payload as ThreatSummary
}

function parseSavedAlertsPage(payload: unknown): SavedAlertsPage {
  if (!isObject(payload)) {
    throw new ThreatApiError(0, 'INVALID_RESPONSE', 'Saved alerts could not be read. Try again.')
  }
  const page = payload as SavedAlertsPage
  if (
    !Array.isArray(page.rows) ||
    !page.rows.every(isSavedAlertSummary) ||
    !Number.isInteger(page.matching_count) || page.matching_count < 0 ||
    !Number.isInteger(page.page) || page.page < 1 ||
    !Number.isInteger(page.page_size) || page.page_size < 1 ||
    !Number.isInteger(page.total_pages) || page.total_pages < 0 ||
    !isObject(page.scope) ||
    (page.scope.from_ts !== null && typeof page.scope.from_ts !== 'string') ||
    (page.scope.to_ts !== null && typeof page.scope.to_ts !== 'string') ||
    !isProvider(page.scope.provider) ||
    (page.scope.run_id !== null && !isOpaqueId(page.scope.run_id)) ||
    !Number.isSafeInteger(page.as_of_commit_seq) || page.as_of_commit_seq < 0
  ) {
    throw new ThreatApiError(0, 'INVALID_RESPONSE', 'Saved alerts could not be read. Try again.')
  }
  return page
}

function parseSavedAlertDetail(payload: unknown): SavedAlertDetail {
  if (!isObject(payload)) {
    throw new ThreatApiError(0, 'INVALID_RESPONSE', 'Alert detail could not be read. Try again.')
  }
  const detail = payload as SavedAlertDetail
  const validAvailability = detail.request_availability === 'available' || detail.request_availability === 'unavailable'
  const validRequest = detail.request_availability === 'available'
    ? isSavedRequestSummary(detail.request)
    : detail.request === null
  if (!isSavedAlertSummary(detail.summary) || !validAvailability || !validRequest) {
    throw new ThreatApiError(0, 'INVALID_RESPONSE', 'Alert detail could not be read. Try again.')
  }
  return detail
}

function mapThreatError(status: number, body: unknown, fallback: string): ThreatApiError {
  const err = isObject(body) && isObject(body.error) ? body.error : null
  const code = typeof err?.code === 'string' ? err.code : ''
  if (status === 502 && code === 'BACKEND_UNREACHABLE') {
    return new ThreatApiError(502, code, 'Local service unavailable. Start or restart the local Prism API, then retry.')
  }
  if (status === 404 && code === 'RECORD_NOT_FOUND') {
    return new ThreatApiError(404, code, 'The requested saved record was not found.')
  }
  if (status === 422 && code === 'INVALID_INPUT') {
    return new ThreatApiError(422, code, 'The submitted alert query is invalid.')
  }
  if (status === 500 && code === 'STORAGE_FAILED') {
    return new ThreatApiError(500, code, 'Saved alerts could not be loaded from local storage. Try again.')
  }
  return new ThreatApiError(status, code || 'THREAT_READ_FAILED', fallback)
}

async function fetchThreatJson(url: string, fallbackMessage: string, signal?: AbortSignal): Promise<unknown> {
  const combinedSignal = signal ? AbortSignal.any([signal, AbortSignal.timeout(12_000)]) : AbortSignal.timeout(12_000)
  let response: Response
  try {
    response = await fetch(url, { cache: 'no-store', signal: combinedSignal })
  } catch (error) {
    if (signal?.aborted) throw error
    throw new ThreatApiError(0, 'NETWORK_ERROR', 'Local service unavailable. Start or restart the local Prism API, then retry.')
  }
  const body = await response.json().catch(() => null)
  if (!response.ok) {
    throw mapThreatError(response.status, body, fallbackMessage)
  }
  return body
}

function validateScopeInputs(params: ThreatQueryParams) {
  if (params.runId && !isOpaqueId(params.runId)) {
    throw new ThreatApiError(404, 'RECORD_NOT_FOUND', 'The requested run ID is not valid.')
  }
  if (params.endpoint && params.endpoint !== 'all' && params.endpoint !== 'unknown' && !isOpaqueId(params.endpoint)) {
    throw new ThreatApiError(404, 'RECORD_NOT_FOUND', 'The requested endpoint selector is not valid.')
  }
}

export async function readThreatSummary(params: ThreatQueryParams = {}, signal?: AbortSignal): Promise<ThreatSummary> {
  validateScopeInputs(params)
  const query = buildScopeSearchParams(params, false)
  const url = `/api/v1/threats/summary${query.size ? `?${query.toString()}` : ''}`
  const body = await fetchThreatJson(url, 'Threat summary could not be loaded. Try again.', signal)
  return parseThreatSummary(body)
}

export async function readSavedAlerts(params: ThreatQueryParams = {}, signal?: AbortSignal): Promise<SavedAlertsPage> {
  validateScopeInputs(params)
  const query = buildScopeSearchParams(params, true)
  const url = `/api/v1/alerts${query.size ? `?${query.toString()}` : ''}`
  const body = await fetchThreatJson(url, 'Saved alerts could not be loaded. Try again.', signal)
  return parseSavedAlertsPage(body)
}

export async function readAlertDetail(alertId: string, signal?: AbortSignal): Promise<SavedAlertDetail> {
  if (!isOpaqueId(alertId)) {
    throw new ThreatApiError(422, 'INVALID_INPUT', 'The alert ID is not valid.')
  }
  const url = `/api/v1/alerts/${encodeURIComponent(alertId)}`
  const body = await fetchThreatJson(url, 'Alert detail could not be loaded. Try again.', signal)
  return parseSavedAlertDetail(body)
}

export function threatViewOutcome(
  summary: ThreatSummary,
  alerts: SavedAlertsPage,
  filtersActive: boolean,
): 'empty' | 'no-alerts' | 'filtered-empty' | 'ready' {
  if (summary.total_alerts > 0 || alerts.matching_count > 0 || alerts.rows.length > 0) return 'ready'
  if (filtersActive) return 'filtered-empty'
  return summary.has_saved_traffic ? 'no-alerts' : 'empty'
}
