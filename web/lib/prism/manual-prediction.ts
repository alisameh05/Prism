import type { ModelId } from './model-discovery'

const maxRequestBytes = 65_536
// Match Python's whitespace-only check on the decoded request.
const requestWhitespace = /^[\p{White_Space}\u001c-\u001f]*$/u
const operationKey = /^[A-Za-z0-9_-]{8,128}$/
const savedId = /^[A-Za-z0-9_-]+$/
const sessionKey = 'prism.manual-prediction.pending'

export type ManualAttempt = {
  operation_key: string
  request_text: string
  model_id: ModelId
  expected_model_version: string
  expected_source: 'trained' | 'mock'
}

type SaveReceipt = {
  operation_key: string
} & (
  | { save_status: 'saved'; request_id: string; alert_id: string | null }
  | { save_status: 'failed' | 'unresolved'; request_id: null; alert_id: null }
)

export type ManualPrediction = {
  model_id: ModelId
  model_version: string
  source: ManualAttempt['expected_source']
  class_id: string
  class_label: string
  classification: 'normal' | 'malicious'
  confidence: number
  inference_time_ms: number
  save_receipt: SaveReceipt
}

type Submission =
  | { kind: 'prediction'; prediction: ManualPrediction }
  | { kind: 'rejected'; message: string; refreshModel?: true }
  | { kind: 'check'; message?: string }

export type ManualRecovery =
  | { kind: 'committed'; prediction: ManualPrediction }
  | { kind: 'retry'; message: string }
  | { kind: 'blocked'; message: string }

export function validateManualRequest(text: string) {
  if (requestWhitespace.test(text)) return 'Enter a request before analysis.'
  if (new TextEncoder().encode(text).byteLength > maxRequestBytes) {
    return 'The request must be 65,536 UTF-8 bytes or fewer.'
  }
  return null
}

export function retainManualAttempt(storage: Storage, attempt: ManualAttempt) {
  storage.setItem(sessionKey, JSON.stringify(attempt))
}

export function readManualAttempt(storage: Storage): ManualAttempt | null {
  const saved = storage.getItem(sessionKey)
  if (saved === null) return null

  const attempt = JSON.parse(saved)
  if (
    typeof attempt?.operation_key !== 'string' || !operationKey.test(attempt.operation_key) ||
    typeof attempt.request_text !== 'string' || validateManualRequest(attempt.request_text) ||
    !['logistic_regression', 'decision_tree', 'ann'].includes(attempt.model_id) ||
    typeof attempt.expected_model_version !== 'string' || !attempt.expected_model_version.trim() ||
    !['trained', 'mock'].includes(attempt.expected_source)
  ) {
    throw new Error('Invalid retained manual prediction.')
  }
  return attempt
}

export function clearManualAttempt(storage: Storage, key: string) {
  if (readManualAttempt(storage)?.operation_key === key) storage.removeItem(sessionKey)
}

function parsePrediction(value: unknown, attempt: ManualAttempt): ManualPrediction | null {
  const prediction = value as ManualPrediction | null
  if (
    prediction?.model_id !== attempt.model_id ||
    prediction.model_version !== attempt.expected_model_version ||
    prediction.source !== attempt.expected_source ||
    (prediction.classification !== 'normal' && prediction.classification !== 'malicious') ||
    typeof prediction.class_id !== 'string' || typeof prediction.class_label !== 'string' ||
    !Number.isFinite(prediction.confidence) || prediction.confidence < 0 || prediction.confidence > 1 ||
    !Number.isFinite(prediction.inference_time_ms) || prediction.inference_time_ms < 0
  ) return null

  const receipt = prediction.save_receipt
  if (receipt?.operation_key !== attempt.operation_key) return null
  if (receipt.save_status === 'saved') {
    if (typeof receipt.request_id !== 'string' || !savedId.test(receipt.request_id)) return null
    if (prediction.classification === 'malicious') {
      if (typeof receipt.alert_id !== 'string' || !savedId.test(receipt.alert_id)) return null
    } else if (receipt.alert_id !== null) return null
  } else if (
    (receipt.save_status !== 'failed' && receipt.save_status !== 'unresolved') ||
    receipt.request_id !== null || receipt.alert_id !== null
  ) return null

  return prediction
}

async function predictionRequest(url: string, init?: RequestInit) {
  try {
    const response = await fetch(url, { cache: 'no-store', signal: AbortSignal.timeout(30_000), ...init })
    return { ok: response.ok, status: response.status, body: await response.json() }
  } catch {
    return { ok: false, status: 0, body: null }
  }
}

export async function submitManualPrediction(attempt: ManualAttempt): Promise<Submission> {
  const { ok, status, body } = await predictionRequest('/api/v1/predictions', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(attempt),
  })
  if (ok) {
    const prediction = parsePrediction(body, attempt)
    return prediction ? { kind: 'prediction', prediction } : { kind: 'check' }
  }

  const code = body?.error?.code
  if (status === 409 && code === 'MODEL_REVISION_MISMATCH') {
    return { kind: 'rejected', message: 'The submitted model revision or provider changed. Check model availability before analyzing again.', refreshModel: true }
  }
  if (status === 503 && code === 'MODEL_UNAVAILABLE') {
    return { kind: 'rejected', message: 'The submitted model is unavailable. Check model availability or choose a ready model.', refreshModel: true }
  }
  if (status === 409 && code === 'OPERATION_KEY_CONFLICT') {
    return { kind: 'rejected', message: 'The analysis key is already in use. Analyze the request again to start a new attempt.' }
  }
  if (status === 413 && code === 'REQUEST_TOO_LARGE') {
    return { kind: 'rejected', message: 'The request must be 65,536 UTF-8 bytes or fewer.' }
  }
  if (status === 422 && code === 'INVALID_INPUT') {
    return { kind: 'rejected', message: 'The local API rejected the request input. Check the request text and try again.' }
  }
  if (status === 422 && code === 'UNKNOWN_MODEL') {
    return { kind: 'rejected', message: 'The local API does not recognize the submitted model. Check model availability.', refreshModel: true }
  }
  if (status === 400 && code === 'INVALID_JSON') {
    return { kind: 'rejected', message: 'The local API could not read the submission. Try analyzing the request again.' }
  }
  if (status === 500 && code === 'PREDICTION_FAILED') {
    return { kind: 'check', message: 'Prediction failed while evaluating the request.' }
  }
  if (status === 502 && code === 'BACKEND_UNREACHABLE') {
    return { kind: 'check', message: 'Local service unavailable. Start or restart the local Prism API, then check the original analysis status.' }
  }
  return { kind: 'check' }
}

export async function recoverManualPrediction(attempt: ManualAttempt): Promise<ManualRecovery> {
  const { ok, status, body } = await predictionRequest(`/api/v1/operations/${attempt.operation_key}`)
  if (status === 404 && body?.error?.code === 'RECORD_NOT_FOUND') {
    // If an earlier POST is still arriving, the same key remains protected by atomic admission.
    return { kind: 'retry', message: 'The local API found no recorded attempt. You can retry the original submission.' }
  }
  if (ok && body?.operation_key === attempt.operation_key && body.kind === 'prediction') {
    if (body.state === 'committed') {
      const prediction = parsePrediction(body.result, attempt)
      if (prediction?.save_receipt.save_status === 'saved') return { kind: 'committed', prediction }
    } else if (
      (body.state === 'failed_uncommitted' || body.state === 'interrupted') &&
      body.retry_eligible === true && body.result === null
    ) {
      return { kind: 'retry', message: 'The original attempt ended without a saved result. You can retry it.' }
    } else if (body.state === 'active') {
      return { kind: 'blocked', message: 'The original analysis is still processing. Check its status again.' }
    } else if (body.state === 'uncertain') {
      return { kind: 'blocked', message: 'The save status is uncertain. Check the original analysis status again.' }
    }
  }
  return { kind: 'blocked', message: 'Could not confirm the original analysis status. Check its status again.' }
}
