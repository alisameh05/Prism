export const modelFamilies = [
  { id: 'logistic_regression', label: 'Logistic Regression' },
  { id: 'decision_tree', label: 'Decision Tree' },
  { id: 'ann', label: 'Artificial Neural Network' },
] as const

export type ModelId = (typeof modelFamilies)[number]['id']

export type ModelAvailability = (typeof modelFamilies)[number] & (
  | { status: 'ready'; source: 'trained' | 'mock'; revision: string }
  | { status: 'unavailable'; reason: string }
)

type ApiModel = {
  model_id: string
  status: string
  source: unknown
  model_version: unknown
  reason?: { message?: unknown } | null
}

export type ModelDiscovery =
  | { status: 'ready'; models: ModelAvailability[] }
  | { status: 'loading' | 'failed'; message: string }

function readModels(response: unknown): ApiModel[] {
  if (!response || typeof response !== 'object' || !('models' in response) || !Array.isArray(response.models)) {
    throw new Error('Invalid model availability response.')
  }
  return response.models
}

export async function discoverModels(signal: AbortSignal): Promise<ModelDiscovery> {
  const options = { cache: 'no-store', signal } as const
  const [catalog, readiness] = await Promise.all([
    fetch('/api/v1/models', options),
    fetch('/api/v1/readiness', options),
  ])

  if (!catalog.ok || !readiness.ok) {
    const errors = await Promise.all([catalog, readiness].filter((response) => !response.ok).map(
      (response) => response.json().catch(() => null),
    ))
    if (errors.some((body) => body?.error?.code === 'BACKEND_UNREACHABLE')) {
      return { status: 'failed', message: 'Cannot reach the local Prism API. Start or restart it, then check model availability again.' }
    }
    throw new Error('Model availability request failed.')
  }

  const [catalogModels, readinessModels] = await Promise.all([
    catalog.json().then(readModels),
    readiness.json().then(readModels),
  ])
  const models = modelFamilies.map<ModelAvailability>((family) => {
    const model = catalogModels.find((entry) => entry?.model_id === family.id)
    const readiness = readinessModels.find((entry) => entry?.model_id === family.id)
    if (
      model?.status === 'ready' && readiness?.status === 'ready' &&
      (model.source === 'trained' || model.source === 'mock') &&
      typeof model.model_version === 'string' && model.model_version.trim() &&
      model.model_version === readiness.model_version && model.source === readiness.source
    ) {
      // FastAPI only advertises a ready mock when explicitly enabled on the server.
      return { ...family, status: 'ready', source: model.source, revision: model.model_version }
    }
    const reason = readiness?.status === 'unavailable' ? readiness.reason?.message : undefined
    return {
      ...family,
      status: 'unavailable',
      reason: typeof reason === 'string' && reason ? reason : 'Model readiness could not be verified. Check model availability again.',
    }
  })
  return { status: 'ready', models }
}
