import type { ModelId } from './model-discovery'
import type { SimulationRun } from './simulation'

export type OverviewModelId = ModelId
export type OverviewProvider = 'trained' | 'mock' | 'all'
export type OverviewRange = '24h' | '7d' | '30d' | 'all'
export type OverviewReason = { code: string; message: string }

export type OverviewScope = {
  from_ts: string | null
  to_ts: string | null
  provider: OverviewProvider
  run_id: string | null
}

export type OverviewScopeFilter = {
  provider: OverviewProvider
  as_of_commit_seq: number
  from_ts?: string
  to_ts?: string
  run_id?: string
}

export type OverviewAlertFilter = OverviewScopeFilter & {
  category?: string
  endpoint?: string
  include_unknown_endpoint?: 'true' | 'false'
}

export type OverviewCategoryBucket = {
  category: string
  category_label: string | null
  count: number
  alert_filter: OverviewAlertFilter
}

export type OverviewTimelineBin = {
  from_ts: string
  to_ts: string | null
  count: number
  history_filter: OverviewScopeFilter
}

export type OverviewTimeline = {
  from_ts: string | null
  to_ts: string | null
  interval_minutes: number | null
  zone: 'UTC'
  bins: OverviewTimelineBin[]
}

export type OverviewActivityData = {
  has_saved_traffic: boolean
  history_filter: OverviewScopeFilter
  total_predictions: number
  normal_predictions: number
  malicious_predictions: number
  malicious_share: number | null
  mean_inference_time_ms: number | null
  mean_inference_sample_count: number
  categories: OverviewCategoryBucket[]
  timeline: OverviewTimeline
}

export type OverviewAlertRow = {
  alert_id: string
  request_id: string
  category: string
  category_label: string | null
  analyzed_at: string
  endpoint: string | null
  confidence: number
  mode: 'manual' | 'simulation' | 'bulk'
  model_id: OverviewModelId
  model_version: string
  source: 'trained' | 'mock'
  run_id: string | null
}

export type OverviewRecentAlertsData = {
  alert_filter: OverviewScopeFilter
  rows: OverviewAlertRow[]
}

export type ReadinessComponent = {
  status: 'ready' | 'unavailable'
  reason: OverviewReason | null
}

export type ReadinessModel = {
  model_id: OverviewModelId
  status: 'ready' | 'unavailable'
  model_version: string | null
  source: 'trained' | 'mock' | null
  reason: OverviewReason | null
}

export type ReadinessData = {
  service: ReadinessComponent
  storage: ReadinessComponent
  sample_pack: ReadinessComponent
  models: ReadinessModel[]
  benchmark_evidence: ReadinessComponent
  active_simulation: SimulationRun | null
}

export type OverviewHeldOutSummary = {
  dataset_revision: string | null
  split_id: string | null
  sample_count: number | null
  model_version: string | null
  protocol: {
    id: string | null
    class_ids: string[] | null
    averaging: Record<string, string | null> | null
    undefined_class: string | null
  } | null
  metrics: {
    accuracy: number | null
    precision: number | null
    recall: number | null
    f1: number | null
    macro_f1: number | null
    weighted_f1: number | null
    attack_false_positive_rate: number | null
    attack_false_negative_rate: number | null
  }
  metric_reasons: Record<string, OverviewReason>
}

export type OverviewSection<T> = {
  status: 'available' | 'unavailable'
  reason: OverviewReason | null
  data: T | null
}

export type OverviewBenchmarkSection = {
  status: 'available' | 'unavailable'
  reason: OverviewReason | null
  selected_model_id: OverviewModelId | null
  model: ReadinessModel | null
  evidence_readiness: ReadinessComponent | null
  data: OverviewHeldOutSummary | null
}

export type OverviewSnapshot = {
  scope: OverviewScope | null
  as_of_commit_seq: number | null
  read_at: string
  activity: OverviewSection<OverviewActivityData>
  recent_alerts: OverviewSection<OverviewRecentAlertsData>
  readiness: OverviewSection<ReadinessData>
  benchmark: OverviewBenchmarkSection
}

export type OverviewQueryParams = {
  from_ts?: string
  to_ts?: string
  provider?: OverviewProvider
  run_id?: string
  as_of_commit_seq?: number
  selected_model_id?: OverviewModelId
}

export class OverviewApiError extends Error {
  readonly status: number
  readonly code: string

  constructor(status: number, code: string, message: string) {
    super(message)
    this.status = status
    this.code = code
  }
}

const rangeHours: Record<Exclude<OverviewRange, 'all'>, number> = {
  '24h': 24,
  '7d': 24 * 7,
  '30d': 24 * 30,
}

export function buildOverviewRangeBounds(range: OverviewRange, now: Date = new Date()): { from_ts?: string; to_ts?: string } {
  if (range === 'all') return {}
  const to = now.toISOString()
  const from = new Date(now.getTime() - rangeHours[range] * 3_600_000).toISOString()
  return { from_ts: from, to_ts: to }
}

export function buildOverviewQuery(params: OverviewQueryParams): string {
  const query = new URLSearchParams()
  if (params.from_ts) query.set('from_ts', params.from_ts)
  if (params.to_ts) query.set('to_ts', params.to_ts)
  if (params.provider) query.set('provider', params.provider)
  if (params.run_id) query.set('run_id', params.run_id)
  if (params.as_of_commit_seq !== undefined) query.set('as_of_commit_seq', String(params.as_of_commit_seq))
  if (params.selected_model_id) query.set('selected_model_id', params.selected_model_id)
  const serialized = query.toString()
  return serialized ? `?${serialized}` : ''
}

function isObject(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value)
}

function assertSection<T>(
  section: unknown,
  name: string,
  checkData: (data: Record<string, unknown>) => boolean,
): OverviewSection<T> {
  if (!isObject(section) || (section.status !== 'available' && section.status !== 'unavailable')) {
    throw new Error(`Invalid overview response: ${name} section is malformed.`)
  }
  if (section.status === 'available') {
    if (section.reason !== null || !isObject(section.data) || !checkData(section.data)) {
      throw new Error(`Invalid overview response: ${name} payload is incomplete.`)
    }
  } else if (section.data !== null || !isObject(section.reason) || typeof section.reason.code !== 'string' || typeof section.reason.message !== 'string') {
    throw new Error(`Invalid overview response: ${name} error metadata is malformed.`)
  }
  return section as OverviewSection<T>
}

function validateBenchmark(section: unknown): OverviewBenchmarkSection {
  assertSection<OverviewHeldOutSummary>(
    section,
    'benchmark',
    (data) => isObject(data.metrics) && isObject(data.metric_reasons),
  )
  const raw = section as Record<string, unknown>
  if (!('selected_model_id' in raw) || !('model' in raw) || !('evidence_readiness' in raw)) {
    throw new Error('Invalid overview response: benchmark fields are incomplete.')
  }
  return section as OverviewBenchmarkSection
}

export function parseOverviewSnapshot(payload: unknown): OverviewSnapshot {
  if (!isObject(payload) || typeof payload.read_at !== 'string' || !payload.read_at) {
    throw new Error('Invalid overview response: missing read_at.')
  }
  if (payload.scope !== null && !isObject(payload.scope)) {
    throw new Error('Invalid overview response: scope is malformed.')
  }
  if (payload.scope === null && payload.as_of_commit_seq !== null) {
    throw new Error('Invalid overview response: null scope requires null cutoff.')
  }
  if (
    payload.scope !== null &&
    (typeof payload.as_of_commit_seq !== 'number' || !Number.isInteger(payload.as_of_commit_seq) || payload.as_of_commit_seq < 0)
  ) {
    throw new Error('Invalid overview response: as_of_commit_seq must be a non-negative integer.')
  }
  return {
    scope: payload.scope as OverviewScope | null,
    as_of_commit_seq: payload.as_of_commit_seq as number | null,
    read_at: payload.read_at,
    activity: assertSection<OverviewActivityData>(
      payload.activity,
      'activity',
      (data) =>
        typeof data.has_saved_traffic === 'boolean' &&
        isObject(data.history_filter) &&
        typeof data.total_predictions === 'number' &&
        typeof data.normal_predictions === 'number' &&
        typeof data.malicious_predictions === 'number' &&
        typeof data.mean_inference_sample_count === 'number' &&
        Array.isArray(data.categories) &&
        isObject(data.timeline) &&
        Array.isArray(data.timeline.bins),
    ),
    recent_alerts: assertSection<OverviewRecentAlertsData>(
      payload.recent_alerts,
      'recent_alerts',
      (data) => isObject(data.alert_filter) && Array.isArray(data.rows),
    ),
    readiness: assertSection<ReadinessData>(
      payload.readiness,
      'readiness',
      (data) =>
        isObject(data.service) &&
        isObject(data.storage) &&
        isObject(data.sample_pack) &&
        Array.isArray(data.models) &&
        isObject(data.benchmark_evidence),
    ),
    benchmark: validateBenchmark(payload.benchmark),
  }
}

export async function fetchOverviewSnapshot(
  params: OverviewQueryParams,
  signal?: AbortSignal,
): Promise<OverviewSnapshot> {
  const url = `/api/v1/overview${buildOverviewQuery(params)}`
  let response: Response
  try {
    response = await fetch(url, { cache: 'no-store', signal })
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error
    if (signal?.aborted) throw error
    throw new OverviewApiError(502, 'BACKEND_UNREACHABLE', 'Cannot reach the local Prism API. Start or restart it, then retry.')
  }

  let body: unknown = null
  try {
    body = await response.json()
  } catch {
    throw new OverviewApiError(response.status, 'INVALID_RESPONSE', 'Overview response could not be parsed.')
  }

  if (!response.ok) {
    const error = isObject(body) && isObject(body.error) ? body.error : null
    const code = typeof error?.code === 'string' ? error.code : 'OVERVIEW_READ_FAILED'
    const message = code === 'BACKEND_UNREACHABLE'
      ? 'Cannot reach the local Prism API. Start or restart it, then retry.'
      : typeof error?.message === 'string' && error.message
        ? error.message
        : 'Overview data could not be loaded.'
    throw new OverviewApiError(response.status, code, message)
  }

  return parseOverviewSnapshot(body)
}

export type OverviewActivityViewState = 'loaded' | 'empty' | 'filtered-empty' | 'unavailable'
export type OverviewAlertsViewState = 'loaded' | 'empty' | 'unavailable'
export type ReadinessCardState = {
  state: 'ready' | 'unavailable'
  detail: string
}

export type OverviewReadinessView = {
  available: boolean
  reason: OverviewReason | null
  service: ReadinessCardState
  storage: ReadinessCardState
  sampleTraffic: ReadinessCardState
  benchmarkEvidence: ReadinessCardState
  models: ReadinessModel[]
  activeSimulation: SimulationRun | null
}

export type OverviewBenchmarkView = {
  selectedModelId: OverviewModelId | null
  modelRevision: string | null
  otherEvidenceUnavailable: boolean
  heldOutSummary: OverviewHeldOutSummary | null
  reason: OverviewReason | null
}

export type OverviewViewState = {
  activityState: OverviewActivityViewState
  alertsState: OverviewAlertsViewState
  recentAlerts: OverviewAlertRow[]
  readiness: OverviewReadinessView
  benchmark: OverviewBenchmarkView
  heldOutSummary: OverviewHeldOutSummary | null
  benchmarkReason: OverviewReason | null
}

function appendScopeParams(query: URLSearchParams, filter: OverviewScopeFilter) {
  query.set('provider', filter.provider)
  query.set('as_of_commit_seq', String(filter.as_of_commit_seq))
  if (filter.from_ts) query.set('from_ts', filter.from_ts)
  if (filter.to_ts) query.set('to_ts', filter.to_ts)
  if (filter.run_id) query.set('run_id', filter.run_id)
}

export function buildTrafficHref(filter?: OverviewScopeFilter | null, fallbackRange: OverviewRange = 'all'): string {
  if (!filter) return fallbackRange === 'all' ? '/traffic' : `/traffic?range=${fallbackRange}`
  const query = new URLSearchParams({ view: 'history' })
  appendScopeParams(query, filter)
  return `/traffic?${query.toString()}`
}

export function buildThreatsHref(filter?: OverviewAlertFilter | null, fallbackRange: OverviewRange = 'all'): string {
  if (!filter) return fallbackRange === 'all' ? '/threats' : `/threats?range=${fallbackRange}`
  const query = new URLSearchParams()
  appendScopeParams(query, filter)
  if (filter.category) query.set('category', filter.category)
  if (filter.endpoint) query.set('endpoint', filter.endpoint)
  if (filter.include_unknown_endpoint !== undefined) query.set('include_unknown_endpoint', filter.include_unknown_endpoint)
  const serialized = query.toString()
  return serialized ? `/threats?${serialized}` : '/threats'
}

export function buildAlertDetailHref(alertId: string): string {
  return `/threats/alerts/${encodeURIComponent(alertId)}`
}

function toCardState(component: ReadinessComponent | undefined, readyDetail: string, fallbackUnavailable: string): ReadinessCardState {
  if (component?.status === 'ready') {
    return { state: 'ready', detail: readyDetail }
  }
  return {
    state: 'unavailable',
    detail: component?.reason?.message ?? fallbackUnavailable,
  }
}

const orderedModelIds: OverviewModelId[] = ['logistic_regression', 'decision_tree', 'ann']

export function deriveOverviewViewState(snapshot: OverviewSnapshot): OverviewViewState {
  const activityData = snapshot.activity.status === 'available' ? snapshot.activity.data : null
  const activityState: OverviewActivityViewState = !activityData
    ? 'unavailable'
    : activityData.total_predictions > 0
      ? 'loaded'
      : activityData.has_saved_traffic
        ? 'filtered-empty'
        : 'empty'

  const alertsData = snapshot.recent_alerts.status === 'available' ? snapshot.recent_alerts.data : null
  const recentAlerts = alertsData ? alertsData.rows.slice(0, 5) : []
  const alertsState: OverviewAlertsViewState = !alertsData
    ? 'unavailable'
    : recentAlerts.length > 0
      ? 'loaded'
      : 'empty'

  const readinessData = snapshot.readiness.status === 'available' ? snapshot.readiness.data : null
  const readinessFallback = snapshot.readiness.reason?.message ?? 'Component readiness could not be loaded.'
  const readinessModels: ReadinessModel[] = orderedModelIds.map((modelId) => {
    const found = readinessData?.models.find((entry) => entry.model_id === modelId)
    if (found) return found
    return {
      model_id: modelId,
      status: 'unavailable',
      model_version: null,
      source: null,
      reason: snapshot.readiness.reason ?? { code: 'READINESS_UNAVAILABLE', message: readinessFallback },
    }
  })

  const readiness: OverviewReadinessView = {
    available: readinessData !== null,
    reason: snapshot.readiness.reason,
    service: toCardState(readinessData?.service, 'Local API connected', readinessFallback),
    storage: toCardState(readinessData?.storage, 'SQLite history ready', readinessFallback),
    sampleTraffic: toCardState(readinessData?.sample_pack, 'Verified held-out sample pack ready', readinessFallback),
    benchmarkEvidence: toCardState(readinessData?.benchmark_evidence, 'Matching benchmark evidence installed', readinessFallback),
    models: readinessModels,
    activeSimulation: readinessData?.active_simulation ?? null,
  }

  const benchmarkSection = snapshot.benchmark
  const heldOutMatches =
    benchmarkSection.status === 'available' &&
    benchmarkSection.data !== null &&
    benchmarkSection.model?.status === 'ready' &&
    benchmarkSection.model.source === 'trained' &&
    Boolean(benchmarkSection.data.model_version) &&
    benchmarkSection.data.model_version === benchmarkSection.model.model_version

  const heldOutSummary = heldOutMatches ? benchmarkSection.data : null
  const benchmarkReason = heldOutMatches
    ? null
    : benchmarkSection.reason ?? { code: 'EVIDENCE_UNAVAILABLE', message: 'Matching held-out benchmark evidence is unavailable.' }

  const benchmark: OverviewBenchmarkView = {
    selectedModelId: benchmarkSection.selected_model_id,
    modelRevision: benchmarkSection.model?.model_version ?? heldOutSummary?.model_version ?? null,
    otherEvidenceUnavailable: heldOutMatches && benchmarkSection.evidence_readiness?.status === 'unavailable',
    heldOutSummary,
    reason: benchmarkReason,
  }

  return {
    activityState,
    alertsState,
    recentAlerts,
    readiness,
    benchmark,
    heldOutSummary,
    benchmarkReason,
  }
}
