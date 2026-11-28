export type TrafficVerdict = 'legitimate' | 'malicious'
export type TrafficMode = 'manual' | 'simulation' | 'bulk'

export type TrafficRequest = {
  id: string
  timestamp: string
  method: string
  endpoint: string
  host: string
  verdict: TrafficVerdict
  category: string | null
  confidence: number
  inferenceMs: number
  mode: TrafficMode
  model: string
  modelId: string
  revision: string
  provider: string
  runId: string | null
  requestText: string
  referenceLabel: string | null
}

const now = Date.UTC(2026, 10, 27, 18, 52)
const ago = (minutes: number) => new Date(now - minutes * 60_000).toISOString()

// Clearly marked fixtures keep the UI usable until the open D4/D5 read contracts are published.
export const trafficFixtures: TrafficRequest[] = [
  { id: 'req_7f2a91c4', timestamp: ago(2), method: 'POST', endpoint: '/api/v1/auth/session', host: 'api.acme.test', verdict: 'legitimate', category: null, confidence: 0.982, inferenceMs: 4.8, mode: 'simulation', model: 'Logistic Regression', modelId: 'logistic_regression', revision: 'mock-lr-01', provider: 'mock', runId: 'run_demo_01', requestText: 'POST /api/v1/auth/session HTTP/1.1\nHost: api.acme.test\nContent-Type: application/json\n\n{"username":"demo_user","password":"[redacted]"}', referenceLabel: null },
  { id: 'req_6e1b38d0', timestamp: ago(8), method: 'GET', endpoint: '/search?q=%27%20OR%201%3D1--', host: 'shop.acme.test', verdict: 'malicious', category: 'SQL injection', confidence: 0.947, inferenceMs: 6.2, mode: 'manual', model: 'Decision Tree', modelId: 'decision_tree', revision: 'mock-tree-01', provider: 'mock', runId: null, requestText: 'GET /search?q=\' OR 1=1-- HTTP/1.1\nHost: shop.acme.test\nUser-Agent: Prism fixture', referenceLabel: null },
  { id: 'req_9a72c814', timestamp: ago(24), method: 'UNKNOWN', endpoint: '', host: '', verdict: 'malicious', category: 'Cross-site scripting', confidence: 0.842, inferenceMs: 6.5, mode: 'bulk', model: 'Artificial Neural Network', modelId: 'ann', revision: 'mock-ann-01', provider: 'mock', runId: 'run_bulk_04', requestText: 'Malformed fixture request with no parseable method or endpoint', referenceLabel: null },
  { id: 'req_54c08ab7', timestamp: ago(17), method: 'GET', endpoint: '/assets/app.css', host: 'www.acme.test', verdict: 'legitimate', category: null, confidence: 0.991, inferenceMs: 3.9, mode: 'bulk', model: 'Artificial Neural Network', modelId: 'ann', revision: 'mock-ann-01', provider: 'mock', runId: 'run_bulk_04', requestText: 'GET /assets/app.css HTTP/1.1\nHost: www.acme.test\nAccept: text/css', referenceLabel: 'legitimate' },
  { id: 'req_3ab85f21', timestamp: ago(31), method: 'POST', endpoint: '/admin/export?format=csv', host: 'portal.acme.test', verdict: 'malicious', category: 'Path traversal', confidence: 0.873, inferenceMs: 7.4, mode: 'simulation', model: 'Logistic Regression', modelId: 'logistic_regression', revision: 'mock-lr-01', provider: 'mock', runId: 'run_demo_01', requestText: 'POST /admin/export?format=csv HTTP/1.1\nHost: portal.acme.test\nX-Forwarded-For: 192.0.2.44', referenceLabel: null },
  { id: 'req_29d7be63', timestamp: ago(54), method: 'PUT', endpoint: '/api/v1/profile', host: 'api.acme.test', verdict: 'legitimate', category: null, confidence: 0.963, inferenceMs: 5.1, mode: 'manual', model: 'Decision Tree', modelId: 'decision_tree', revision: 'mock-tree-01', provider: 'mock', runId: null, requestText: 'PUT /api/v1/profile HTTP/1.1\nHost: api.acme.test\nContent-Type: application/json\n\n{"displayName":"Sam Example"}', referenceLabel: null },
  { id: 'req_18c3f9a2', timestamp: ago(78), method: 'GET', endpoint: '/catalog/items?page=2', host: 'shop.acme.test', verdict: 'legitimate', category: null, confidence: 0.976, inferenceMs: 4.2, mode: 'bulk', model: 'Artificial Neural Network', modelId: 'ann', revision: 'mock-ann-01', provider: 'mock', runId: 'run_bulk_04', requestText: 'GET /catalog/items?page=2 HTTP/1.1\nHost: shop.acme.test\nAccept: application/json', referenceLabel: 'legitimate' },
  { id: 'req_0fa47c91', timestamp: ago(112), method: 'POST', endpoint: '/upload/../../etc/passwd', host: 'files.acme.test', verdict: 'malicious', category: 'Path traversal', confidence: 0.921, inferenceMs: 8.1, mode: 'manual', model: 'Logistic Regression', modelId: 'logistic_regression', revision: 'mock-lr-01', provider: 'mock', runId: null, requestText: 'POST /upload/../../etc/passwd HTTP/1.1\nHost: files.acme.test\nContent-Length: 0', referenceLabel: null },
  { id: 'req_81d5a640', timestamp: ago(190), method: 'GET', endpoint: '/health', host: 'api.acme.test', verdict: 'legitimate', category: null, confidence: 0.997, inferenceMs: 3.4, mode: 'simulation', model: 'Decision Tree', modelId: 'decision_tree', revision: 'mock-tree-01', provider: 'mock', runId: 'run_demo_01', requestText: 'GET /health HTTP/1.1\nHost: api.acme.test\nAccept: */*', referenceLabel: null },
  { id: 'req_724ce839', timestamp: ago(255), method: 'POST', endpoint: '/login?next=%3Cscript%3E', host: 'portal.acme.test', verdict: 'malicious', category: 'Cross-site scripting', confidence: 0.904, inferenceMs: 6.8, mode: 'bulk', model: 'Artificial Neural Network', modelId: 'ann', revision: 'mock-ann-01', provider: 'mock', runId: 'run_bulk_04', requestText: 'POST /login?next=%3Cscript%3E HTTP/1.1\nHost: portal.acme.test\nContent-Type: application/x-www-form-urlencoded', referenceLabel: 'malicious' },
  { id: 'req_1b6a0d52', timestamp: ago(360), method: 'GET', endpoint: '/docs', host: 'api.acme.test', verdict: 'legitimate', category: null, confidence: 0.988, inferenceMs: 4.1, mode: 'manual', model: 'Logistic Regression', modelId: 'logistic_regression', revision: 'mock-lr-01', provider: 'mock', runId: null, requestText: 'GET /docs HTTP/1.1\nHost: api.acme.test\nAccept: text/html', referenceLabel: null },
  { id: 'req_d49e2a77', timestamp: ago(470), method: 'POST', endpoint: '/v1/exec?cmd=curl%20example.test', host: 'edge.acme.test', verdict: 'malicious', category: 'Command injection', confidence: 0.889, inferenceMs: 7.2, mode: 'simulation', model: 'Decision Tree', modelId: 'decision_tree', revision: 'mock-tree-01', provider: 'mock', runId: 'run_demo_01', requestText: 'POST /v1/exec?cmd=curl%20example.test HTTP/1.1\nHost: edge.acme.test\nContent-Type: application/json', referenceLabel: null },
  { id: 'req_34a9c51f', timestamp: ago(600), method: 'GET', endpoint: '/favicon.ico', host: 'www.acme.test', verdict: 'legitimate', category: null, confidence: 0.995, inferenceMs: 3.7, mode: 'bulk', model: 'Artificial Neural Network', modelId: 'ann', revision: 'mock-ann-01', provider: 'mock', runId: 'run_bulk_04', requestText: 'GET /favicon.ico HTTP/1.1\nHost: www.acme.test\nAccept: image/avif,image/webp', referenceLabel: 'legitimate' },
]

export function getTrafficRequests(): TrafficRequest[] {
  return [...trafficFixtures].sort((a, b) => b.timestamp.localeCompare(a.timestamp))
}

export function getTrafficRequest(requestId: string): TrafficRequest | undefined {
  return trafficFixtures.find((request) => request.id === requestId)
}
