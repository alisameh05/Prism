import { getThreatAlertForRequest } from '@/lib/prism/threat-service'
import { getTrafficRequests } from '@/lib/prism/traffic-service'

export type OverviewModelId = 'logistic_regression' | 'decision_tree' | 'ann'
export type OverviewPanelState = 'loading' | 'ready' | 'empty' | 'error' | 'unavailable'

export type OverviewPrediction = {
  id: string
  alertId?: string
  timestamp: string
  endpoint?: string
  method?: string
  modelId: OverviewModelId
  modelRevision: string
  source: 'mock' | 'trained'
  verdict: 'legitimate' | 'malicious'
  category?: string
  confidence: number
  inferenceTimeMs: number
}

export type OverviewSnapshot = {
  provenance: 'mock'
  timeZone: string
  models: Array<{
    id: OverviewModelId
    name: string
    revision: string | null
    state: 'ready' | 'unavailable'
    source: 'mock' | 'trained' | null
    reason?: string
  }>
  service: { state: OverviewPanelState; label: string; detail: string }
  storage: { state: OverviewPanelState; label: string; detail: string }
  sampleTraffic: { state: OverviewPanelState; label: string; detail: string }
  activityState: OverviewPanelState
  alertsState: OverviewPanelState
  benchmark: {
    state: OverviewPanelState
    detail: string
  }
  predictions: OverviewPrediction[]
}

const modelNames: Record<OverviewModelId, string> = {
  logistic_regression: 'Logistic Regression',
  decision_tree: 'Decision Tree',
  ann: 'Artificial Neural Network',
}

/** Replace this fixture-backed adapter with the finalized local read APIs when D6/D7 are published. */
export async function getOverviewSnapshot(): Promise<OverviewSnapshot> {
  const predictions: OverviewPrediction[] = getTrafficRequests().map((request) => ({
    id: request.id,
    alertId: getThreatAlertForRequest(request.id)?.id,
    timestamp: request.timestamp,
    method: request.method,
    endpoint: request.endpoint,
    modelId: request.modelId as OverviewModelId,
    modelRevision: request.revision,
    source: 'mock',
    verdict: request.verdict,
    category: request.category ?? undefined,
    confidence: request.confidence,
    inferenceTimeMs: request.inferenceMs,
  }))

  return {
    provenance: 'mock',
    timeZone: Intl.DateTimeFormat().resolvedOptions().timeZone || 'Local time',
    models: [
      { id: 'logistic_regression', name: modelNames.logistic_regression, revision: 'mock-lr-r3', state: 'ready', source: 'mock' },
      { id: 'decision_tree', name: modelNames.decision_tree, revision: 'mock-tree-r2', state: 'ready', source: 'mock' },
      { id: 'ann', name: modelNames.ann, revision: null, state: 'unavailable', source: null, reason: 'No model artifact is installed.' },
    ],
    service: { state: 'unavailable', label: 'Local service unavailable', detail: 'The finalized local readiness API is not connected in this frontend build.' },
    storage: { state: 'unavailable', label: 'History storage unavailable', detail: 'The local persistence service is not connected in this frontend build.' },
    sampleTraffic: { state: 'ready', label: 'Sample traffic available', detail: 'Development fixture pack · mock data only' },
    activityState: 'ready',
    alertsState: 'ready',
    benchmark: { state: 'unavailable', detail: 'No matching held-out benchmark evidence is installed. Trained metrics and a current recommendation are intentionally withheld.' },
    predictions,
  }
}
