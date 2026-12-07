import type { ModelId } from './model-discovery'

export const maxSearchBytes = 1024
export const defaultHistoryPageSize = 25
export const opaqueIdPattern = /^[A-Za-z0-9_-]+$/

export type HistoryMode = 'manual' | 'simulation' | 'bulk'
export type HistoryVerdict = 'normal' | 'malicious'
export type HistoryProvider = 'trained' | 'mock' | 'all'
export type HistoryProviderFilter = 'auto' | HistoryProvider
export type HistorySortBy = 'timestamp' | 'confidence' | 'inference_time_ms'
export type HistorySortOrder = 'asc' | 'desc'

export type SavedRequestSummary = {
  request_id: string
  analyzed_at: string
  method: string
  endpoint: string | null
  mode: HistoryMode
  model_id: ModelId
  model_name: string
  model_version: string
  source: 'trained' | 'mock'
  verdict: HistoryVerdict
  class_id: string
  class_label: string | null
  confidence: number
  inference_time_ms: number
  run_id: string | null
}

export type RequestHistoryPage = {
  rows: SavedRequestSummary[]
  matching_count: number
  page: number
  page_size: number
  total_pages: number
  scope: {
    from_ts: string | null
    to_ts: string | null
    provider: HistoryProvider
    run_id: string | null
  }
  as_of_commit_seq: number
}

export type SavedRequestDetail = {
  summary: SavedRequestSummary
  request_text: string | null
  request_text_availability: 'available' | 'unavailable'
  reference_label: string | null
  alert_id: string | null
}

export type HistoryQueryFilters = {
  search: string
  mode: 'all' | HistoryMode
  modelId: 'all' | ModelId
  verdict: 'all' | HistoryVerdict
  category: 'all' | string
  provider: HistoryProviderFilter
  runId: string | null
  fromTs: string | null
  toTs: string | null
  sortBy: HistorySortBy
  sortOrder: HistorySortOrder
  pageSize?: number
}

export type HistoryPagination = {
  page: number
  asOfCommitSeq?: number | null
  pinnedProvider?: HistoryProvider | null
}

export type HistoryCategoryOption = {
  category: string
  label: string
}

export class RequestHistoryError extends Error {
  readonly status: number
  readonly code: string

  constructor(status: number, code: string, message: string) {
    super(message)
    this.status = status
    this.code = code
  }
}

export function isOpaqueId(value: string | null | undefined): value is string {
  return typeof value === 'string' && opaqueIdPattern.test(value)
}

export function validateSearchQuery(search: string): string | null {
  if (new TextEncoder().encode(search).byteLength > maxSearchBytes) {
    return 'Search text must be 1,024 UTF-8 bytes or fewer.'
  }
  return null
}

export function buildHistoryQueryPayload(filters: HistoryQueryFilters, pagination: HistoryPagination) {
  const payload: Record<string, unknown> = {
    sort_by: filters.sortBy,
    sort_order: filters.sortOrder,
    page: pagination.page,
    page_size: filters.pageSize ?? defaultHistoryPageSize,
  }
  const search = filters.search.trim()
  if (search) payload.search = search
  if (filters.mode !== 'all') payload.mode = filters.mode
  if (filters.modelId !== 'all') payload.model_id = filters.modelId
  if (filters.verdict !== 'all') payload.verdict = filters.verdict
  if (filters.category !== 'all' && filters.category.trim()) payload.category = filters.category.trim()
  if (filters.fromTs) payload.from_ts = filters.fromTs
  if (filters.toTs) payload.to_ts = filters.toTs
  if (filters.runId) payload.run_id = filters.runId

  const effectiveProvider = filters.provider === 'auto'
    ? (pagination.asOfCommitSeq != null ? pagination.pinnedProvider ?? undefined : undefined)
    : filters.provider
  if (effectiveProvider) payload.provider = effectiveProvider
  if (pagination.asOfCommitSeq != null) payload.as_of_commit_seq = pagination.asOfCommitSeq

  return payload
}

function isSummary(value: unknown): value is SavedRequestSummary {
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
    (row.run_id === null || typeof row.run_id === 'string'),
  )
}

function parseHistoryPage(data: unknown): RequestHistoryPage {
  const page = data as RequestHistoryPage | null
  if (
    !page ||
    typeof page !== 'object' ||
    !Array.isArray(page.rows) ||
    !page.rows.every(isSummary) ||
    !Number.isInteger(page.matching_count) || page.matching_count < 0 ||
    !Number.isInteger(page.page) || page.page < 1 ||
    !Number.isInteger(page.page_size) || page.page_size < 1 ||
    !Number.isInteger(page.total_pages) || page.total_pages < 0 ||
    !page.scope ||
    (page.scope.provider !== 'trained' && page.scope.provider !== 'mock' && page.scope.provider !== 'all') ||
    !Number.isSafeInteger(page.as_of_commit_seq) || page.as_of_commit_seq < 0
  ) {
    throw new RequestHistoryError(0, 'INVALID_RESPONSE', 'Saved request history could not be read. Try again.')
  }
  return page
}

function parseRequestDetail(data: unknown): SavedRequestDetail {
  const detail = data as SavedRequestDetail | null
  if (
    !detail ||
    typeof detail !== 'object' ||
    !isSummary(detail.summary) ||
    (detail.request_text_availability !== 'available' && detail.request_text_availability !== 'unavailable') ||
    (detail.request_text_availability === 'available' ? typeof detail.request_text !== 'string' : detail.request_text !== null) ||
    (detail.reference_label !== null && typeof detail.reference_label !== 'string') ||
    (detail.alert_id !== null && !isOpaqueId(detail.alert_id))
  ) {
    throw new RequestHistoryError(0, 'INVALID_RESPONSE', 'Saved request detail could not be read. Try again.')
  }
  return detail
}

function mapHistoryError(status: number, body: unknown, fallback: string): RequestHistoryError {
  const err = (body as { error?: { code?: unknown; message?: unknown } } | null)?.error
  const code = typeof err?.code === 'string' ? err.code : ''
  if (status === 502 && code === 'BACKEND_UNREACHABLE') {
    return new RequestHistoryError(502, code, 'Local service unavailable. Start or restart the local Prism API, then retry.')
  }
  if (status === 404 && code === 'RECORD_NOT_FOUND') {
    return new RequestHistoryError(404, code, 'The requested saved record was not found.')
  }
  if (status === 422 && code === 'INVALID_INPUT') {
    return new RequestHistoryError(422, code, 'The submitted history query is invalid.')
  }
  if (status === 500 && code === 'STORAGE_FAILED') {
    return new RequestHistoryError(500, code, 'Saved history could not be loaded from local storage. Try again.')
  }
  return new RequestHistoryError(status, code || 'REQUEST_FAILED', fallback)
}

async function requestJson(
  url: string,
  init: RequestInit,
  fallbackMessage: string,
  signal?: AbortSignal,
): Promise<unknown> {
  const combinedSignal = signal ? AbortSignal.any([signal, AbortSignal.timeout(12_000)]) : AbortSignal.timeout(12_000)
  let response: Response
  try {
    response = await fetch(url, { ...init, cache: 'no-store', signal: combinedSignal })
  } catch (error) {
    if (signal?.aborted) throw error
    throw new RequestHistoryError(0, 'NETWORK_ERROR', 'Local service unavailable. Start or restart the local Prism API, then retry.')
  }
  const body = await response.json().catch(() => null)
  if (!response.ok) {
    throw mapHistoryError(response.status, body, fallbackMessage)
  }
  return body
}

export async function queryRequestHistory(
  filters: HistoryQueryFilters,
  pagination: HistoryPagination,
  signal?: AbortSignal,
): Promise<RequestHistoryPage> {
  const searchError = validateSearchQuery(filters.search)
  if (searchError) {
    throw new RequestHistoryError(422, 'INVALID_INPUT', searchError)
  }
  if (filters.runId !== null && !isOpaqueId(filters.runId)) {
    throw new RequestHistoryError(404, 'RECORD_NOT_FOUND', 'The requested run ID is not valid.')
  }
  const payload = buildHistoryQueryPayload(filters, pagination)
  const body = await requestJson('/api/v1/requests/query', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  }, 'Request history could not be loaded. Try again.', signal)
  return parseHistoryPage(body)
}

export async function readRequestDetail(requestId: string, signal?: AbortSignal): Promise<SavedRequestDetail> {
  if (!isOpaqueId(requestId)) {
    throw new RequestHistoryError(422, 'INVALID_INPUT', 'The request ID is not valid.')
  }
  const body = await requestJson(
    `/api/v1/requests/${encodeURIComponent(requestId)}`,
    {},
    'Saved request detail could not be loaded. Try again.',
    signal,
  )
  return parseRequestDetail(body)
}

export async function readHistoryCategories(
  provider: HistoryProviderFilter,
  runId: string | null,
  signal?: AbortSignal,
): Promise<HistoryCategoryOption[]> {
  if (runId !== null && !isOpaqueId(runId)) return []
  const params = new URLSearchParams()
  if (provider !== 'auto') params.set('provider', provider)
  if (runId) params.set('run_id', runId)
  const combinedSignal = signal ? AbortSignal.any([signal, AbortSignal.timeout(8_000)]) : AbortSignal.timeout(8_000)
  try {
    const response = await fetch(`/api/v1/threats/summary${params.size ? `?${params}` : ''}`, {
      cache: 'no-store',
      signal: combinedSignal,
    })
    if (!response.ok) return []
    const data = await response.json().catch(() => null) as {
      categories?: Array<{ category?: unknown; category_label?: unknown }>
    } | null
    if (!Array.isArray(data?.categories)) return []
    return data.categories
      .filter((entry): entry is { category: string; category_label?: string | null } =>
        typeof entry?.category === 'string' && entry.category.trim().length > 0)
      .map((entry) => ({
        category: entry.category,
        label: typeof entry.category_label === 'string' && entry.category_label.trim()
          ? entry.category_label
          : entry.category,
      }))
  } catch {
    return []
  }
}

export function hasActiveHistoryFilters(filters: HistoryQueryFilters): boolean {
  return Boolean(
    filters.search.trim() ||
    filters.mode !== 'all' ||
    filters.modelId !== 'all' ||
    filters.verdict !== 'all' ||
    filters.category !== 'all' ||
    filters.provider !== 'auto' ||
    filters.fromTs !== null ||
    filters.toTs !== null,
  )
}

export function historyRowOutcome(page: RequestHistoryPage, filtersActive: boolean): 'empty' | 'filtered-empty' | 'ready' {
  if (page.rows.length > 0 || page.matching_count > 0) return 'ready'
  return filtersActive ? 'filtered-empty' : 'empty'
}
