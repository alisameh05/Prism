export const benchmarkModels = [
  { id: 'logistic_regression', name: 'Logistic Regression' },
  { id: 'decision_tree', name: 'Decision Tree' },
  { id: 'ann', name: 'Artificial Neural Network' },
] as const

export type BenchmarkModelId = (typeof benchmarkModels)[number]['id']
export type EvidenceStatus = 'current' | 'historical' | 'unavailable'

export type BenchmarkReason = {
  code: string
  message: string
}

export type BenchmarkClass = {
  index: number
  class_id: string
  display_label: string
  source_labels: string[]
}

export type BenchmarkModelStatus = {
  model_version: string | null
  source: 'trained' | null
  installed_revision: string | null
  evidence_revision: string | null
  evidence_is_current: boolean
}

export type BenchmarkValidationMeasurement = {
  dataset_revision: string
  split_id: string | null
  sample_count: number
  model_version: string | null
  protocol: {
    class_ids: string[]
    averaging: string
    undefined_class: string
  } | null
  measurement_conditions: {
    hardware: string
    software_versions: Record<string, string>
    timing_protocol: string
    timing_sample_count: number
  }
  macro_f1: number | null
  false_positive_rate: number | null
  attack_recall: number | null
  inference_latency_ms: number | null
  metric_reasons: Partial<Record<'macro_f1' | 'false_positive_rate' | 'attack_recall' | 'inference_latency_ms', BenchmarkReason>>
}

export type BenchmarkHeldOutStatus = {
  status: EvidenceStatus
  reason: BenchmarkReason | null
}

export type BenchmarkHeldOutProtocol = {
  id: string | null
  class_ids: string[] | null
  averaging: {
    precision: string | null
    recall: string | null
    f1: string | null
    macro_f1: string | null
    weighted_f1: string | null
  } | null
  undefined_class: string | null
}

export type BenchmarkHeldOutClassResult = {
  class_id: string
  support: number
  metrics: {
    precision: number | null
    recall: number | null
    f1: number | null
  }
  metric_reasons: Partial<Record<'precision' | 'recall' | 'f1', BenchmarkReason>>
}

export type BenchmarkConfusionMatrix = {
  class_ids: string[]
  counts: number[][]
  row_shares: Array<Array<number | null>>
  row_share_reasons: Record<string, BenchmarkReason>
}

export type BenchmarkHeldOutResult = {
  dataset_revision: string | null
  split_id: string | null
  sample_count: number | null
  model_version: string | null
  protocol: BenchmarkHeldOutProtocol | null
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
  metric_reasons: Record<string, BenchmarkReason>
  per_class: BenchmarkHeldOutClassResult[] | null
  confusion_matrix: BenchmarkConfusionMatrix | null
  detail_reasons: Partial<Record<'per_class' | 'confusion_matrix' | 'reference_support', BenchmarkReason>>
}

export type BenchmarkHeldOutModel = BenchmarkHeldOutStatus & {
  result: BenchmarkHeldOutResult | null
}

export type BenchmarkExportedCohort = {
  split: 'train' | 'validation' | 'test' | 'external'
  split_id: string
  sample_count: number
  dataset_revision?: string | null
}

export type BenchmarkObservation = {
  value: number | null
  reason?: BenchmarkReason
}

export type BenchmarkComputationalMetricRecord = BenchmarkObservation & {
  unit: string
  cohort?: BenchmarkExportedCohort | null
  scope?: string | null
  aggregates?: Record<string, BenchmarkObservation>
  aggregates_reason?: BenchmarkReason
}

export type BenchmarkComputationalMetric = {
  status: EvidenceStatus
  reason: BenchmarkReason | null
  record: BenchmarkComputationalMetricRecord | null
}

export type BenchmarkComputationalMetricKey =
  | 'training_wall_time'
  | 'peak_training_ram'
  | 'inference_latency'
  | 'throughput'
  | 'serialized_model_size'

export type BenchmarkComputationalRecord = {
  dataset_revision: string
  model_version: string
  measurement_conditions: {
    hardware: string
    software_versions: Record<string, string>
    timing_protocol: string
  }
  metrics: Record<BenchmarkComputationalMetricKey, BenchmarkComputationalMetric>
}

export type BenchmarkExportedRecord<T> = {
  status: EvidenceStatus
  reason: BenchmarkReason | null
  record: T | null
}

export type BenchmarkExperimentResultRecord = {
  value: unknown
  unit?: string | null
  cohort?: BenchmarkExportedCohort | null
  reason?: BenchmarkReason
}

export type BenchmarkExperimentRecord = {
  model_id: BenchmarkModelId
  model_version: string
  dataset_revision: string
  configuration: Record<string, unknown>
  seed: number
  changed_variable: string
  cohort: BenchmarkExportedCohort
  protocol: string
  measurement_conditions: {
    hardware: string
    software_versions: Record<string, string>
  }
  results: Record<string, BenchmarkExportedRecord<BenchmarkExperimentResultRecord>>
  results_reason?: BenchmarkReason
  evidence_file_ids?: string[]
  evidence_file_ids_reason?: BenchmarkReason
}

export type BenchmarkExperiments = {
  status: EvidenceStatus
  reason: BenchmarkReason | null
  records: Record<string, BenchmarkExportedRecord<BenchmarkExperimentRecord>>
}

export type BenchmarkDatasetSplit = {
  split_id: string
  size: number
  label_support: Record<string, number>
}

export type BenchmarkDatasetPreparationRecord = {
  dataset_revision: string
  label_schema_version: number
  class_ids: string[]
  splits: Record<'train' | 'validation' | 'test', BenchmarkDatasetSplit>
  preprocessing: {
    feature_schema_version: number
    feature_names: string[]
    fit_split_id: string
    preprocessor_sha256: string
  }
  label_verification?: Record<string, unknown> | null
  cleaning?: Record<string, unknown> | null
  duplicate_grouping?: Record<string, unknown> | null
  training_subset?: Record<string, unknown> | null
  context_reasons?: Partial<Record<'label_verification' | 'cleaning' | 'duplicate_grouping' | 'training_subset', BenchmarkReason>>
}

export type BenchmarkEvidenceFile = {
  file_id: string
  title: string
  availability: 'available' | 'unavailable'
  url: string | null
}

export type BenchmarkResponse = {
  benchmark_schema_version: 1
  bundle_id: string
  dataset_revision: string
  feature_schema_version: number
  feature_names: string[]
  label_schema_version: number
  classes: BenchmarkClass[]
  evaluation_split: 'test'
  split_id: string
  models: Record<BenchmarkModelId, BenchmarkModelStatus>
  evidence_is_current: boolean
  measurements: {
    validation?: Partial<Record<BenchmarkModelId, BenchmarkValidationMeasurement>>
    held_out?: Record<BenchmarkModelId, BenchmarkHeldOutModel>
  } | null
  recommendation: {
    recommended_model_ids: BenchmarkModelId[]
    reason: BenchmarkReason | null
  }
  current_recommendation_available: boolean
  held_out_comparison: BenchmarkHeldOutStatus
  computational: Record<BenchmarkModelId, BenchmarkExportedRecord<BenchmarkComputationalRecord>>
  experiments: BenchmarkExperiments
  dataset_preparation: BenchmarkExportedRecord<BenchmarkDatasetPreparationRecord>
  files: BenchmarkEvidenceFile[]
}

export type DerivedBenchmarkModel = {
  id: BenchmarkModelId
  name: string
  status: BenchmarkModelStatus
  validation: BenchmarkValidationMeasurement | null
  heldOut: BenchmarkHeldOutModel | null
  computational: BenchmarkExportedRecord<BenchmarkComputationalRecord>
}

export type DerivedExperimentItem = BenchmarkExportedRecord<BenchmarkExperimentRecord> & {
  id: string
}

export type BenchmarkView = {
  raw: BenchmarkResponse
  evidenceStatus: 'current' | 'historical'
  recommendation: {
    available: boolean
    recommendedModelIds: BenchmarkModelId[]
    isTie: boolean
    reason: BenchmarkReason | null
  }
  heldOutComparison: {
    status: EvidenceStatus
    reason: BenchmarkReason | null
    chartComparable: boolean
  }
  models: Record<BenchmarkModelId, DerivedBenchmarkModel>
  classes: BenchmarkClass[]
  experiments: {
    status: EvidenceStatus
    reason: BenchmarkReason | null
    records: DerivedExperimentItem[]
  }
  datasetPreparation: BenchmarkExportedRecord<BenchmarkDatasetPreparationRecord>
  files: BenchmarkEvidenceFile[]
}

export class BenchmarkApiError extends Error {
  readonly status: number
  readonly code: string

  constructor(status: number, code: string, message: string) {
    super(message)
    this.status = status
    this.code = code
  }
}

const EVIDENCE_URL_PATTERN = /^\/api\/v1\/evidence\/files\/[A-Za-z0-9_-]{1,128}$/

export function isSafeEvidenceFileUrl(url: unknown): url is string {
  return typeof url === 'string' && EVIDENCE_URL_PATTERN.test(url)
}

function isObject(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value)
}

function hasAllModelKeys(value: unknown): value is Record<BenchmarkModelId, unknown> {
  return isObject(value) && benchmarkModels.every(({ id }) => isObject(value[id]))
}

export function parseBenchmarkResponse(payload: unknown): BenchmarkResponse {
  if (!isObject(payload)) throw new Error('Invalid benchmark response: expected an object.')
  if (
    payload.benchmark_schema_version !== 1 ||
    typeof payload.bundle_id !== 'string' ||
    typeof payload.dataset_revision !== 'string' ||
    typeof payload.feature_schema_version !== 'number' ||
    !Array.isArray(payload.feature_names) ||
    typeof payload.label_schema_version !== 'number' ||
    !Array.isArray(payload.classes) ||
    payload.evaluation_split !== 'test' ||
    typeof payload.split_id !== 'string' ||
    typeof payload.evidence_is_current !== 'boolean' ||
    typeof payload.current_recommendation_available !== 'boolean' ||
    !hasAllModelKeys(payload.models) ||
    !isObject(payload.recommendation) ||
    !Array.isArray(payload.recommendation.recommended_model_ids) ||
    !isObject(payload.held_out_comparison) ||
    !hasAllModelKeys(payload.computational) ||
    !isObject(payload.experiments) ||
    !isObject(payload.experiments.records) ||
    !isObject(payload.dataset_preparation) ||
    !Array.isArray(payload.files)
  ) {
    throw new Error('Invalid benchmark response: missing required BenchmarkResponse fields.')
  }
  return payload as unknown as BenchmarkResponse
}

async function fetchLocalEndpoint(
  url: string,
  signal: AbortSignal | undefined,
  baseUrl: string,
  fallbackMessage: string,
): Promise<Response> {
  let response: Response
  try {
    response = await fetch(`${baseUrl}${url}`, { cache: 'no-store', signal })
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error
    if (signal?.aborted) throw error
    throw new BenchmarkApiError(502, 'BACKEND_UNREACHABLE', 'Cannot reach the local Prism API. Start or restart it, then retry.')
  }

  if (!response.ok) {
    const body = await response.json().catch(() => null)
    const error = isObject(body) && isObject(body.error) ? body.error : null
    const code = typeof error?.code === 'string' ? error.code : 'BENCHMARK_READ_FAILED'
    const message = code === 'BACKEND_UNREACHABLE'
      ? 'Cannot reach the local Prism API. Start or restart it, then retry.'
      : typeof error?.message === 'string' && error.message
        ? error.message
        : fallbackMessage
    throw new BenchmarkApiError(response.status, code, message)
  }

  return response
}

export async function fetchBenchmarkSnapshot(signal?: AbortSignal, baseUrl = ''): Promise<BenchmarkResponse> {
  const response = await fetchLocalEndpoint('/api/v1/benchmark', signal, baseUrl, 'Benchmark evidence could not be loaded.')
  let body: unknown = null
  try {
    body = await response.json()
  } catch {
    throw new BenchmarkApiError(response.status, 'INVALID_RESPONSE', 'Benchmark response could not be parsed.')
  }
  return parseBenchmarkResponse(body)
}

export function deriveBenchmarkView(response: BenchmarkResponse): BenchmarkView {
  const recommendationAvailable = Boolean(
    response.current_recommendation_available &&
    response.evidence_is_current &&
    response.recommendation.recommended_model_ids.length > 0,
  )
  const recommendedModelIds = recommendationAvailable ? response.recommendation.recommended_model_ids : []

  const models = Object.fromEntries(
    benchmarkModels.map(({ id, name }) => [
      id,
      {
        id,
        name,
        status: response.models[id],
        validation: response.measurements?.validation?.[id] ?? null,
        heldOut: response.measurements?.held_out?.[id] ?? null,
        computational: response.computational[id],
      },
    ]),
  ) as Record<BenchmarkModelId, DerivedBenchmarkModel>

  return {
    raw: response,
    evidenceStatus: response.evidence_is_current ? 'current' : 'historical',
    recommendation: {
      available: recommendationAvailable,
      recommendedModelIds,
      isTie: recommendedModelIds.length > 1,
      reason: response.recommendation.reason,
    },
    heldOutComparison: {
      status: response.held_out_comparison.status,
      reason: response.held_out_comparison.reason,
      chartComparable: response.held_out_comparison.status === 'current',
    },
    models,
    classes: response.classes,
    experiments: {
      status: response.experiments.status,
      reason: response.experiments.reason,
      records: Object.entries(response.experiments.records).map(([id, entry]) => ({ id, ...entry })),
    },
    datasetPreparation: response.dataset_preparation,
    files: response.files.map((file) => ({
      ...file,
      url: file.availability === 'available' && isSafeEvidenceFileUrl(file.url) ? file.url : null,
    })),
  }
}

export type EvidenceDownloadResult =
  | {
    ok: true
    filename: string
    contentType: string
    contentLength: number
    bytes: Uint8Array
  }
  | {
    ok: false
    status: number
    code: string
    message: string
  }

function extractDispositionFilename(header: string | null): string {
  if (!header) return 'evidence'
  const match = header.match(/filename="([A-Za-z0-9._-]+)"/)
  return match?.[1] || 'evidence'
}

export async function downloadEvidenceFile(url: string, signal?: AbortSignal, baseUrl = ''): Promise<EvidenceDownloadResult> {
  if (!isSafeEvidenceFileUrl(url)) {
    return {
      ok: false,
      status: 400,
      code: 'EVIDENCE_FILE_UNAVAILABLE',
      message: 'Only indexed local evidence URLs can be downloaded.',
    }
  }

  try {
    const response = await fetchLocalEndpoint(url, signal, baseUrl, 'The requested evidence file is unavailable.')
    const bytes = new Uint8Array(await response.arrayBuffer())
    const rawLength = response.headers.get('content-length')?.trim() ?? ''
    const contentLength = /^\d+$/.test(rawLength) ? Number(rawLength) : bytes.byteLength

    return {
      ok: true,
      filename: extractDispositionFilename(response.headers.get('content-disposition')),
      contentType: response.headers.get('content-type') ?? 'application/octet-stream',
      contentLength,
      bytes,
    }
  } catch (error) {
    if (error instanceof BenchmarkApiError) {
      return {
        ok: false,
        status: error.status,
        code: error.code === 'BENCHMARK_READ_FAILED' ? 'EVIDENCE_FILE_UNAVAILABLE' : error.code,
        message: error.message,
      }
    }
    throw error
  }
}
