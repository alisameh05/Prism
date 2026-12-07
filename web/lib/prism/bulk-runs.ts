import type { BulkValidation } from './bulk-validation'
import type { ModelId } from './model-discovery'

export const defaultBulkPageSize = 50

const sessionKey = 'prism.bulk-run.binding'
const operationKeyPattern = /^[A-Za-z0-9_-]{8,128}$/
const runIdPattern = /^[A-Za-z0-9_-]+$/
const modelIds = new Set<ModelId>(['logistic_regression', 'decision_tree', 'ann'])
const runStates = new Set<BulkRunState>(['starting', 'running', 'completed', 'interrupted', 'failed'])

export type BulkRunState = 'starting' | 'running' | 'completed' | 'interrupted' | 'failed'

export type BulkStartRequest = {
  operation_key: string
  staging_id: string
  model_id: ModelId
  expected_model_version: string
  expected_source: 'trained' | 'mock'
}

export type BulkPrediction = {
  model_id: ModelId
  model_version: string
  source: 'trained' | 'mock'
  analyzed_at: string
  class_id: string
  class_label: string
  classification: 'normal' | 'malicious'
  confidence: number
  inference_time_ms: number
}

export type BulkItem = {
  run_item_id: string
  record_number: number
  validation_state: 'valid' | 'rejected'
  validation_reason: 'blank_request' | 'request_too_large' | null
  inference_state: 'pending' | 'succeeded' | 'failed' | 'skipped'
  inference_reason: 'prediction_failed' | null
  save_state: 'pending' | 'saved' | 'failed' | 'not_applicable'
  save_reason: 'storage_failed' | null
  prediction: BulkPrediction | null
  request_id: string | null
  alert_id: string | null
  reference_label: string | null
  reference_class_id: string | null
  evaluation_eligible: boolean
  evaluation_exclusion_reason: 'absent_reference_label' | 'unrecognized_reference_label' | null
}

export type BulkEvaluation = {
  eligible_for_evaluation: number
  coverage_denominator: number
  accuracy: number | null
  macro_f1: number | null
  included_class_ids: string[]
  reference_support: { class_id: string; support: number }[]
  complete: boolean
  unavailable_reason: 'no_eligible_predictions' | 'class_order_unavailable' | null
}

export type BulkRunSnapshot = {
  run_id: string
  mode: 'bulk'
  model_id: ModelId
  model_version: string
  source: 'trained' | 'mock'
  bundle_id: string
  input_source: { staging_id: string; file_name: string }
  state: BulkRunState
  created_at: string
  updated_at: string
  finished_at: string | null
  validation: Omit<BulkValidation, 'staging_id'>
  counts: {
    data_records: number
    rejected_at_validation: number
    submitted_for_inference: number
    predicted: number
    failed_at_inference: number
    saved: number
    failed_at_save: number
  }
  observed: {
    verdict_counts: { normal: number; malicious: number }
    category_counts: Record<string, number>
    verdict_denominator: number
    complete: boolean
  }
  evaluation: BulkEvaluation
  progress_incomplete: boolean
  failure_reason: { code: 'PREDICTION_FAILED' | 'STORAGE_FAILED' | 'INTERNAL_ERROR' } | null
  items: {
    rows: BulkItem[]
    matching_count: number
    page: number
    page_size: number
    total_pages: number
  }
}

export type BulkBinding = { start: BulkStartRequest } | { runId: string }

export type StartBulkResult =
  | { kind: 'run'; snapshot: BulkRunSnapshot }
  | { kind: 'stage_expired'; message: string }
  | { kind: 'stage_used'; message: string }
  | { kind: 'rejected'; message: string; refreshModel?: true }
  | { kind: 'check'; message?: string }

export type BulkRecoveryResult =
  | { kind: 'committed'; snapshot: BulkRunSnapshot }
  | { kind: 'not_found'; message: string }
  | { kind: 'blocked'; message: string }

export type BulkReadResult =
  | { kind: 'run'; snapshot: BulkRunSnapshot }
  | { kind: 'not_found'; message: string }
  | { kind: 'error'; message: string }
  | { kind: 'aborted' }

function isValidStart(start: unknown): start is BulkStartRequest {
  const value = start as Partial<BulkStartRequest> | null
  return Boolean(
    value &&
    typeof value.operation_key === 'string' && operationKeyPattern.test(value.operation_key) &&
    typeof value.staging_id === 'string' && value.staging_id.trim().length > 0 &&
    typeof value.model_id === 'string' && modelIds.has(value.model_id as ModelId) &&
    typeof value.expected_model_version === 'string' && value.expected_model_version.trim().length > 0 &&
    (value.expected_source === 'trained' || value.expected_source === 'mock'),
  )
}

export function retainBulkBinding(storage: Storage, binding: BulkBinding) {
  storage.setItem(sessionKey, JSON.stringify(binding))
}

export function readBulkBinding(storage: Storage): BulkBinding | null {
  const saved = storage.getItem(sessionKey)
  if (saved === null) return null
  const parsed = JSON.parse(saved) as Partial<{ start: unknown; runId: unknown }> | null
  if (parsed && 'start' in parsed && isValidStart(parsed.start)) {
    return { start: parsed.start }
  }
  if (parsed && 'runId' in parsed && typeof parsed.runId === 'string' && runIdPattern.test(parsed.runId)) {
    return { runId: parsed.runId }
  }
  throw new Error('Invalid retained bulk batch binding.')
}

export function clearBulkBinding(storage: Storage) {
  storage.removeItem(sessionKey)
}

export function isActiveBulkRun(run: Pick<BulkRunSnapshot, 'state'> | null) {
  return run !== null && (run.state === 'starting' || run.state === 'running')
}

function isNonNegativeInt(value: unknown): value is number {
  return typeof value === 'number' && Number.isInteger(value) && value >= 0
}

export function parseBulkRunSnapshot(value: unknown): BulkRunSnapshot | null {
  const run = value as Partial<BulkRunSnapshot> | null
  if (
    !run ||
    typeof run.run_id !== 'string' || !runIdPattern.test(run.run_id) ||
    run.mode !== 'bulk' ||
    !modelIds.has(run.model_id as ModelId) ||
    typeof run.model_version !== 'string' || !run.model_version.trim() ||
    (run.source !== 'trained' && run.source !== 'mock') ||
    typeof run.bundle_id !== 'string' ||
    !runStates.has(run.state as BulkRunState) ||
    typeof run.input_source?.staging_id !== 'string' ||
    typeof run.input_source?.file_name !== 'string' ||
    typeof run.progress_incomplete !== 'boolean'
  ) {
    return null
  }

  const { validation, counts, observed, evaluation, items } = run
  if (
    !validation || typeof validation.file_name !== 'string' ||
    !isNonNegativeInt(validation.data_records) || validation.data_records < 1 ||
    !isNonNegativeInt(validation.usable_records) || validation.usable_records < 1 ||
    !isNonNegativeInt(validation.rejected_records) ||
    !Array.isArray(validation.rejections) ||
    !isNonNegativeInt(validation.label_coverage?.eligible_count) ||
    !isNonNegativeInt(validation.label_coverage?.unrecognized_count) ||
    !isNonNegativeInt(validation.label_coverage?.absent_count)
  ) {
    return null
  }

  if (
    !counts ||
    !isNonNegativeInt(counts.data_records) ||
    !isNonNegativeInt(counts.rejected_at_validation) ||
    !isNonNegativeInt(counts.submitted_for_inference) ||
    !isNonNegativeInt(counts.predicted) ||
    !isNonNegativeInt(counts.failed_at_inference) ||
    !isNonNegativeInt(counts.saved) ||
    !isNonNegativeInt(counts.failed_at_save)
  ) {
    return null
  }

  if (
    !observed ||
    !isNonNegativeInt(observed.verdict_counts?.normal) ||
    !isNonNegativeInt(observed.verdict_counts?.malicious) ||
    !observed.category_counts || typeof observed.category_counts !== 'object' ||
    !isNonNegativeInt(observed.verdict_denominator) ||
    typeof observed.complete !== 'boolean'
  ) {
    return null
  }

  if (
    !evaluation ||
    !isNonNegativeInt(evaluation.eligible_for_evaluation) ||
    !isNonNegativeInt(evaluation.coverage_denominator) ||
    (evaluation.accuracy !== null && typeof evaluation.accuracy !== 'number') ||
    (evaluation.macro_f1 !== null && typeof evaluation.macro_f1 !== 'number') ||
    !Array.isArray(evaluation.included_class_ids) ||
    !Array.isArray(evaluation.reference_support) ||
    typeof evaluation.complete !== 'boolean'
  ) {
    return null
  }

  if (
    !items || !Array.isArray(items.rows) ||
    !isNonNegativeInt(items.matching_count) ||
    !isNonNegativeInt(items.page) || items.page < 1 ||
    !isNonNegativeInt(items.page_size) || items.page_size < 1 ||
    !isNonNegativeInt(items.total_pages) || items.total_pages < 1
  ) {
    return null
  }

  return run as BulkRunSnapshot
}

async function bulkRequest(url: string, init?: RequestInit, timeoutMs = 15_000) {
  try {
    const signal = init?.signal
      ? AbortSignal.any([init.signal, AbortSignal.timeout(timeoutMs)])
      : AbortSignal.timeout(timeoutMs)
    const response = await fetch(url, { cache: 'no-store', ...init, signal })
    return { ok: response.ok, status: response.status, body: await response.json().catch(() => null), aborted: false }
  } catch (error) {
    const aborted = error instanceof DOMException && error.name === 'AbortError' && Boolean(init?.signal?.aborted)
    return { ok: false, status: 0, body: null, aborted }
  }
}

export async function startBulkRun(start: BulkStartRequest): Promise<StartBulkResult> {
  const { ok, status, body } = await bulkRequest('/api/v1/runs/bulk', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(start),
  }, 30_000)

  if (ok) {
    const snapshot = parseBulkRunSnapshot(body)
    return snapshot
      ? { kind: 'run', snapshot }
      : { kind: 'check', message: 'Batch start response could not be verified. Checking batch status.' }
  }

  const code = body?.error?.code
  if (status === 404 && code === 'RECORD_NOT_FOUND') {
    return {
      kind: 'stage_expired',
      message: 'The staged CSV was not found or has expired. Revalidate the CSV to create a new stage before starting.',
    }
  }
  if (status === 409 && code === 'STAGING_ALREADY_USED') {
    return {
      kind: 'stage_used',
      message: 'This staged CSV already belongs to a batch. Revalidate or choose another CSV for a new batch.',
    }
  }
  if (status === 409 && code === 'MODEL_REVISION_MISMATCH') {
    return {
      kind: 'rejected',
      refreshModel: true,
      message: 'The selected model revision, provider, or label map changed. Check model availability or revalidate the CSV.',
    }
  }
  if (status === 503 && code === 'MODEL_UNAVAILABLE') {
    return {
      kind: 'rejected',
      refreshModel: true,
      message: 'The selected model is unavailable. Check model availability or choose a ready model.',
    }
  }
  if (status === 422 && code === 'UNKNOWN_MODEL') {
    return {
      kind: 'rejected',
      refreshModel: true,
      message: 'The local API does not recognize the selected model. Check model availability.',
    }
  }
  if (status === 409 && code === 'OPERATION_KEY_CONFLICT') {
    return {
      kind: 'rejected',
      message: 'This batch key is already bound to another submission. Analyze the CSV again to start a new batch.',
    }
  }
  if (status === 422 && code === 'INVALID_INPUT') {
    return {
      kind: 'rejected',
      message: 'The local API rejected the batch start request. Check your staged CSV and model selection.',
    }
  }
  if (status === 400 && code === 'INVALID_JSON') {
    return {
      kind: 'rejected',
      message: 'The local API could not read the batch start submission. Try starting again.',
    }
  }
  if (status === 502 && code === 'BACKEND_UNREACHABLE') {
    return {
      kind: 'check',
      message: 'Local service unavailable. Check the local Prism API, then check batch status.',
    }
  }
  return { kind: 'check' }
}

export async function recoverBulkStart(operationKey: string): Promise<BulkRecoveryResult> {
  const { ok, status, body } = await bulkRequest(`/api/v1/operations/${encodeURIComponent(operationKey)}`)
  if (status === 404 && body?.error?.code === 'RECORD_NOT_FOUND') {
    return {
      kind: 'not_found',
      message: 'No committed batch was found for the original start. You can retry the original start or check status again.',
    }
  }
  if (ok && body?.operation_key === operationKey && body.kind === 'bulk_start') {
    if (body.state === 'committed') {
      const snapshot = parseBulkRunSnapshot(body.result)
      if (snapshot) return { kind: 'committed', snapshot }
    } else if (
      (body.state === 'failed_uncommitted' || body.state === 'interrupted') &&
      body.retry_eligible === true && body.result === null
    ) {
      return {
        kind: 'not_found',
        message: 'The original batch start did not commit. You can retry the original start.',
      }
    } else if (body.state === 'failed_uncommitted' || body.state === 'interrupted') {
      return { kind: 'blocked', message: 'The batch start ended without a confirmed result and cannot be retried automatically.' }
    } else if (body.state === 'active') {
      return { kind: 'blocked', message: 'The batch start is still being admitted. Check batch status again.' }
    } else if (body.state === 'uncertain') {
      return { kind: 'blocked', message: 'The batch start outcome is uncertain. Check batch status again.' }
    }
  }
  return { kind: 'blocked', message: 'Could not confirm the original batch start status. Check batch status again.' }
}

export async function readBulkRun(
  runId: string,
  page = 1,
  pageSize = defaultBulkPageSize,
  signal?: AbortSignal,
): Promise<BulkReadResult> {
  const params = new URLSearchParams({ page: String(page), page_size: String(pageSize) })
  const { ok, status, body, aborted } = await bulkRequest(
    `/api/v1/runs/bulk/${encodeURIComponent(runId)}?${params}`,
    signal ? { signal } : undefined,
  )
  if (aborted) return { kind: 'aborted' }
  if (ok) {
    const snapshot = parseBulkRunSnapshot(body)
    return snapshot
      ? { kind: 'run', snapshot }
      : { kind: 'error', message: 'Batch status response could not be verified.' }
  }
  if (status === 404 && body?.error?.code === 'RECORD_NOT_FOUND') {
    return { kind: 'not_found', message: 'The requested bulk batch was not found.' }
  }
  if (status === 502 && body?.error?.code === 'BACKEND_UNREACHABLE') {
    return { kind: 'error', message: 'Local service unavailable. Check the local Prism API and retry.' }
  }
  return { kind: 'error', message: 'Batch status could not be loaded. Retry to check confirmed progress.' }
}

export function describeBulkState(run: BulkRunSnapshot): {
  badgeStatus: 'processing' | 'success' | 'warning' | 'error'
  label: string
  summary: string
} {
  const { counts, state, failure_reason: failureReason, progress_incomplete: incomplete } = run
  if (state === 'starting') {
    return {
      badgeStatus: 'processing',
      label: 'Starting',
      summary: 'Batch admitted. Waiting for inference to begin…',
    }
  }
  if (state === 'running') {
    return {
      badgeStatus: 'processing',
      label: 'Running',
      summary: `Analyzing usable requests (${counts.predicted + counts.failed_at_inference} of ${run.validation.usable_records} settled).`,
    }
  }
  if (state === 'completed') {
    const hasPartial = counts.rejected_at_validation > 0 || counts.failed_at_inference > 0 || counts.failed_at_save > 0
    if (!hasPartial) {
      return {
        badgeStatus: 'success',
        label: 'Completed',
        summary: `Batch complete. ${counts.saved} ${counts.saved === 1 ? 'prediction' : 'predictions'} saved.`,
      }
    }
    return {
      badgeStatus: 'warning',
      label: 'Completed',
      summary: `Batch complete with partial outcomes: ${counts.saved} saved of ${counts.predicted} predicted (${counts.rejected_at_validation} rejected at validation, ${counts.failed_at_inference} failed at inference, ${counts.failed_at_save} failed at save).`,
    }
  }
  if (state === 'interrupted') {
    return {
      badgeStatus: 'warning',
      label: 'Interrupted',
      summary: incomplete
        ? 'Batch was interrupted before all claimed or pending rows settled. Confirmed counts and saved links are retained.'
        : 'Batch was interrupted before completion. Confirmed counts and saved links are retained.',
    }
  }
  if (failureReason?.code === 'PREDICTION_FAILED') {
    return {
      badgeStatus: 'error',
      label: 'Failed',
      summary: 'Batch failed. Every usable request failed inference (0 predicted, 0 saved). Revalidate the CSV to start a deliberate new batch.',
    }
  }
  if (failureReason?.code === 'STORAGE_FAILED') {
    return {
      badgeStatus: 'error',
      label: 'Failed',
      summary: incomplete
        ? 'Batch stopped after a storage verification failure with incomplete progress. Confirmed counts and saved links are retained.'
        : 'Batch stopped after a storage verification failure. Confirmed outcomes are retained.',
    }
  }
  return {
    badgeStatus: 'error',
    label: 'Failed',
    summary: 'Batch failed due to an internal error. Confirmed outcomes are retained.',
  }
}

export function describeEvaluationZeroCoverage(run: BulkRunSnapshot): string {
  const { evaluation, validation } = run
  if (evaluation.coverage_denominator === 0) {
    return isActiveBulkRun(run)
      ? 'No confirmed predictions are available yet, so accuracy and macro F1 are undefined (N/A).'
      : 'No predictions succeeded (0 / 0 coverage), so accuracy and macro F1 are undefined (N/A).'
  }
  const { eligible_count: eligible, unrecognized_count: unrecognized, absent_count: absent } = validation.label_coverage
  if (eligible === 0) {
    if (unrecognized > 0 && absent === 0) {
      return `All usable records carried unrecognized reference labels, so labeled coverage is 0 / ${evaluation.coverage_denominator} and accuracy and macro F1 are undefined (N/A).`
    }
    if (absent > 0 && unrecognized === 0) {
      return `No reference labels were supplied for usable records, so labeled coverage is 0 / ${evaluation.coverage_denominator} and accuracy and macro F1 are undefined (N/A).`
    }
    return `No usable records had an eligible mapped reference label (labels were missing or unrecognized), so labeled coverage is 0 / ${evaluation.coverage_denominator} and accuracy and macro F1 are undefined (N/A).`
  }
  return `None of the ${evaluation.coverage_denominator} confirmed predictions had an eligible mapped reference label, so accuracy and macro F1 are undefined (N/A).`
}
