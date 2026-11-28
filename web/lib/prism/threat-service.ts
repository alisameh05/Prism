import { getTrafficRequest, getTrafficRequests, type TrafficMode, type TrafficRequest } from '@/lib/prism/traffic-service'

export type ThreatAlert = {
  id: string
  requestId: string
  timestamp: string
  category: string
  endpoint: string | null
  confidence: number
  mode: TrafficMode
  model: string
  modelId: string
  revision: string
  provider: string
}

export type ThreatReadState = 'ready' | 'loading' | 'error' | 'unavailable'

// Replace this fixture adapter when the D4-D6 alert read contracts are published.
export const threatAlertFixtures: ThreatAlert[] = getTrafficRequests()
  .filter((request) => request.verdict === 'malicious')
  .map((request) => ({
    id: `alert_${request.id.slice(4)}`,
    requestId: request.id,
    timestamp: request.timestamp,
    category: request.category ?? 'Uncategorized',
    endpoint: request.endpoint || null,
    confidence: request.confidence,
    mode: request.mode,
    model: request.model,
    modelId: request.modelId,
    revision: request.revision,
    provider: request.provider,
  }))
  .sort((a, b) => b.timestamp.localeCompare(a.timestamp) || a.id.localeCompare(b.id))

export type ThreatDetail = { alert: ThreatAlert; request?: TrafficRequest }

export function getThreatAlerts(): ThreatAlert[] {
  return [...threatAlertFixtures]
}

export function getThreatAlert(alertId: string): ThreatDetail | undefined {
  const alert = threatAlertFixtures.find((item) => item.id === alertId)
  if (!alert) return undefined
  return { alert, request: getTrafficRequest(alert.requestId) }
}

export function getThreatAlertForRequest(requestId: string): ThreatAlert | undefined {
  return threatAlertFixtures.find((alert) => alert.requestId === requestId)
}
