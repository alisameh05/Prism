import type { ModelId } from './model-discovery'

export const simulationPath = '/api/v1/runs/simulation'
export const simulationControlsHref = '/testing?mode=simulation'
export const defaultSimulationRate = 2

export const simulationStates = {
  starting: 'Starting', running: 'Running', pausing: 'Pausing', paused: 'Paused',
  stopping: 'Stopping', stopped: 'Stopped', completed: 'Completed', failed: 'Failed', interrupted: 'Interrupted',
} as const

export type SimulationState = keyof typeof simulationStates
type Reason = { code: string; message: string }

export type SimulationRun = {
  run_id: string
  mode: 'simulation'
  model_id: ModelId
  model_version: string
  source: 'trained' | 'mock'
  state: SimulationState
  effective_requests_per_second: number | null
  sample_count: number
  saved_count: number
  failed_count: number
  inference_failed_count: number
  storage_failed_count: number
  progress_incomplete: boolean
  failure_reason: Reason | null
}

export type SimulationStart = {
  operation_key: string
  model_id: ModelId
  expected_model_version: string
  expected_source: 'trained' | 'mock'
  requests_per_second: number
}

export type SimulationControl = { action: 'pause' | 'resume' | 'stop' }
  | { action: 'set_speed'; requests_per_second: number }

export function isActiveSimulation(run: SimulationRun | null) {
  return run !== null && ['starting', 'running', 'pausing', 'paused', 'stopping'].includes(run.state)
}

export function isSimulationRate(rate: number) {
  return Number.isFinite(rate) && rate >= 0.5 && rate <= 10
}

export class SimulationApiError extends Error {
  readonly status: number
  readonly code: string

  constructor(status: number, code: string, message: string) {
    super(message)
    this.status = status
    this.code = code
  }
}

async function request(path: string, method?: 'POST' | 'PATCH', body?: SimulationStart | SimulationControl) {
  const response = await fetch(path, {
    cache: 'no-store', signal: AbortSignal.timeout(12_000), method,
    headers: method ? { 'Content-Type': 'application/json' } : undefined,
    body: method ? JSON.stringify(body) : undefined,
  })
  const data: unknown = await response.json()
  if (!response.ok) {
    const reason = (data as { error?: Reason } | null)?.error
    throw new SimulationApiError(response.status, reason?.code ?? '', reason?.message ?? 'The simulation request failed.')
  }
  return data
}

function readRun(data: unknown): SimulationRun {
  const run = data as SimulationRun | null
  if (!run || run.mode !== 'simulation' || !/^[A-Za-z0-9_-]+$/.test(run.run_id ?? '') ||
    !Object.hasOwn(simulationStates, run.state) || typeof run.model_version !== 'string' ||
    !Number.isInteger(run.sample_count) || !Number.isInteger(run.saved_count) || !Number.isInteger(run.failed_count)) {
    throw new Error('Invalid simulation snapshot.')
  }
  return run
}

export async function readCurrentSimulation() {
  const data = await request(`${simulationPath}/current`)
  return data === null ? null : readRun(data)
}

export async function readSimulation(runId: string) {
  return readRun(await request(`${simulationPath}/${encodeURIComponent(runId)}`))
}

export async function startSimulation(start: SimulationStart) {
  return readRun(await request(simulationPath, 'POST', start))
}

export async function controlSimulation(runId: string, control: SimulationControl) {
  return readRun(await request(`${simulationPath}/${encodeURIComponent(runId)}`, 'PATCH', control))
}

export function isMissingRecord(error: unknown) {
  return error instanceof SimulationApiError && error.status === 404 && error.code === 'RECORD_NOT_FOUND'
}

export async function findSimulationStart(key: string) {
  let data: { kind?: string; state?: string; result?: unknown } | null
  try {
    data = await request(`/api/v1/operations/${encodeURIComponent(key)}`) as typeof data
  } catch (error) {
    if (isMissingRecord(error)) return null
    throw error
  }
  if (data?.kind !== 'simulation_start' || data.state !== 'committed') throw new Error('Unconfirmed simulation start.')
  return readRun(data.result)
}

export async function readSamplePack() {
  const data = await request('/api/v1/readiness') as { sample_pack?: { status?: string; reason?: Reason | null } } | null
  if (data?.sample_pack?.status === 'ready') return null
  if (data?.sample_pack?.status === 'unavailable') {
    return data.sample_pack.reason?.message ?? 'The verified held-out sample pack is unavailable.'
  }
  throw new Error('Invalid sample pack readiness.')
}
