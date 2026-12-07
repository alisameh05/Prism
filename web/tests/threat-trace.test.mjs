import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { mkdtemp, rm } from 'node:fs/promises'
import { createServer } from 'node:http'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { createInterface } from 'node:readline'
import { test } from 'node:test'
import next from 'next'
import {
  ThreatApiError,
  buildAlertDetailHref,
  buildRequestFromAlertHref,
  buildThreatQueryString,
  buildThreatReturnScope,
  filterToScopeState,
  readAlertDetail,
  readSavedAlerts,
  readThreatSummary,
  sanitizeThreatReturnQuery,
  threatViewOutcome,
} from '../lib/prism/threat-service.ts'

function sampleSummary(overrides = {}) {
  return {
    scope: {
      from_ts: '2026-12-02T09:59:00.000Z',
      to_ts: '2026-12-02T10:01:00.000Z',
      provider: 'all',
      run_id: null,
      category: null,
      endpoint: null,
      include_unknown_endpoint: null,
    },
    as_of_commit_seq: 7,
    read_at: '2026-12-02T10:01:00.000Z',
    has_saved_traffic: true,
    alert_filter: {
      from_ts: '2026-12-02T09:59:00.000Z',
      to_ts: '2026-12-02T10:01:00.000Z',
      provider: 'all',
      as_of_commit_seq: 7,
    },
    total_alerts: 4,
    distinct_categories: 2,
    unknown_endpoint_count: 2,
    unknown_endpoint_filter: {
      from_ts: '2026-12-02T09:59:00.000Z',
      to_ts: '2026-12-02T10:01:00.000Z',
      provider: 'all',
      as_of_commit_seq: 7,
      endpoint: 'unknown',
    },
    categories: [
      {
        category: 'sql_injection',
        category_label: 'SQL Injection',
        count: 3,
        alert_filter: {
          from_ts: '2026-12-02T09:59:00.000Z',
          to_ts: '2026-12-02T10:01:00.000Z',
          provider: 'all',
          as_of_commit_seq: 7,
          category: 'sql_injection',
        },
      },
    ],
    known_endpoints: [
      {
        endpoint: '/fixture?view=demo&q=<script>',
        endpoint_filter: 'alert-manual-attack',
        count: 2,
        alert_filter: {
          from_ts: '2026-12-02T09:59:00.000Z',
          to_ts: '2026-12-02T10:01:00.000Z',
          provider: 'all',
          as_of_commit_seq: 7,
          endpoint: 'alert-manual-attack',
          include_unknown_endpoint: 'false',
        },
      },
    ],
    timeline: {
      from_ts: '2026-12-02T09:59:00.000Z',
      to_ts: '2026-12-02T10:01:00.000Z',
      interval_minutes: 1,
      zone: 'UTC',
      bins: [
        {
          from_ts: '2026-12-02T09:59:00.000Z',
          to_ts: '2026-12-02T10:00:00.000Z',
          count: 2,
          alert_filter: {
            from_ts: '2026-12-02T09:59:00.000Z',
            to_ts: '2026-12-02T10:00:00.000Z',
            provider: 'all',
            as_of_commit_seq: 7,
          },
        },
      ],
    },
    ...overrides,
  }
}

function sampleAlertRow(overrides = {}) {
  return {
    alert_id: 'alert-manual-attack',
    request_id: 'request-manual-attack',
    category: 'sql_injection',
    category_label: 'SQL Injection',
    analyzed_at: '2026-12-02T10:00:30.000Z',
    endpoint: '/fixture?view=demo',
    confidence: 0.91,
    mode: 'manual',
    model_id: 'logistic_regression',
    model_version: 'lr-b6-fixture',
    source: 'trained',
    run_id: null,
    ...overrides,
  }
}

test('buildThreatQueryString and filterToScopeState keep selectors, provider, and cutoff without invalid combinations', () => {
  const summary = sampleSummary()
  const knownScope = filterToScopeState(summary.known_endpoints[0].alert_filter)
  assert.deepEqual(knownScope, {
    fromTs: '2026-12-02T09:59:00.000Z',
    toTs: '2026-12-02T10:01:00.000Z',
    provider: 'all',
    runId: null,
    asOfCommitSeq: 7,
    category: 'all',
    endpoint: 'alert-manual-attack',
    includeUnknownEndpoint: 'false',
  })

  assert.equal(
    buildThreatQueryString(knownScope),
    '?from_ts=2026-12-02T09%3A59%3A00.000Z&to_ts=2026-12-02T10%3A01%3A00.000Z&provider=all&as_of_commit_seq=7&endpoint=alert-manual-attack&include_unknown_endpoint=false',
  )

  const unknownScope = filterToScopeState(summary.unknown_endpoint_filter)
  assert.equal(unknownScope.endpoint, 'unknown')
  assert.equal(unknownScope.includeUnknownEndpoint, null)
  assert.doesNotMatch(buildThreatQueryString(unknownScope), /include_unknown_endpoint=false/)

  // Guard against accidental endpoint=unknown + include_unknown_endpoint=false in manual query building
  assert.doesNotMatch(
    buildThreatQueryString({
      endpoint: 'unknown',
      includeUnknownEndpoint: 'false',
      provider: 'trained',
      asOfCommitSeq: 5,
    }),
    /include_unknown_endpoint/,
  )
})

test('readThreatSummary and readSavedAlerts propagate summary selectors, provider, and cutoff across drill-downs and paging', async (t) => {
  const seenUrls = []
  const summary = sampleSummary()
  const fetchMock = t.mock.method(globalThis, 'fetch', async (url, init) => {
    seenUrls.push({ url, cache: init?.cache })
    if (String(url).startsWith('/api/v1/threats/summary')) {
      return Response.json(summary)
    }
    if (String(url).startsWith('/api/v1/alerts')) {
      return Response.json({
        rows: [sampleAlertRow()],
        matching_count: 2,
        page: seenUrls.filter((entry) => entry.url.startsWith('/api/v1/alerts?')).length === 2 ? 2 : 1,
        page_size: 1,
        total_pages: 2,
        scope: { from_ts: '2026-12-02T09:59:00.000Z', to_ts: '2026-12-02T10:01:00.000Z', provider: 'all', run_id: null },
        as_of_commit_seq: 7,
      })
    }
    throw new Error(`Unexpected URL ${url}`)
  })

  const loadedSummary = await readThreatSummary({ provider: 'auto' })
  assert.equal(loadedSummary.as_of_commit_seq, 7)
  assert.equal(seenUrls[0].url, '/api/v1/threats/summary')
  assert.equal(seenUrls[0].cache, 'no-store')

  // Drill into known endpoint using summary-provided alert_filter
  const endpointScope = filterToScopeState(loadedSummary.known_endpoints[0].alert_filter)
  const page1 = await readSavedAlerts({ ...endpointScope, page: 1, pageSize: 1 })
  assert.equal(page1.matching_count, 2)
  assert.equal(seenUrls[1].url, '/api/v1/alerts?from_ts=2026-12-02T09%3A59%3A00.000Z&to_ts=2026-12-02T10%3A01%3A00.000Z&provider=all&as_of_commit_seq=7&endpoint=alert-manual-attack&include_unknown_endpoint=false&page=1&page_size=1')

  // Page 2 keeps pinned cutoff and provider
  const page2 = await readSavedAlerts({ ...endpointScope, page: 2, pageSize: 1 })
  assert.equal(page2.page, 2)
  assert.equal(page2.as_of_commit_seq, 7)
  assert.match(seenUrls[2].url, /as_of_commit_seq=7/)
  assert.match(seenUrls[2].url, /provider=all/)
  assert.match(seenUrls[2].url, /page=2/)
  assert.equal(fetchMock.mock.callCount(), 3)
})

test('readAlertDetail distinguishes unavailable related evidence from missing alert and rejects invalid IDs', async (t) => {
  const alertSummary = sampleAlertRow({ endpoint: null })
  const fetchMock = t.mock.method(globalThis, 'fetch', async () =>
    Response.json({
      summary: alertSummary,
      request: null,
      request_availability: 'unavailable',
    }),
  )

  const partial = await readAlertDetail('alert-manual-attack')
  assert.equal(partial.summary.alert_id, 'alert-manual-attack')
  assert.equal(partial.summary.request_id, 'request-manual-attack')
  assert.equal(partial.request_availability, 'unavailable')
  assert.equal(partial.request, null)

  fetchMock.mock.mockImplementationOnce(async () =>
    Response.json(
      { error: { code: 'RECORD_NOT_FOUND', message: 'The requested saved record was not found.' } },
      { status: 404 },
    ),
  )
  await assert.rejects(
    readAlertDetail('missing-alert'),
    (error) => error instanceof ThreatApiError && error.status === 404 && error.code === 'RECORD_NOT_FOUND',
  )
  await assert.rejects(
    readAlertDetail('bad/alert?x=1'),
    (error) => error instanceof ThreatApiError && error.status === 422 && error.code === 'INVALID_INPUT',
  )
})

test('buildThreatReturnScope, detail hrefs, and threatViewOutcome preserve safe scopes and states', () => {
  const returnScope = buildThreatReturnScope({
    range: '24h',
    fromTs: '2026-12-02T09:59:00.000Z',
    toTs: '2026-12-02T10:00:00.000Z',
    provider: 'all',
    runId: 'run-sim-1',
    asOfCommitSeq: 7,
    category: 'sql_injection',
    endpoint: 'alert-manual-attack',
    includeUnknownEndpoint: 'false',
    page: 2,
  })
  assert.match(returnScope, /^\?/)
  assert.match(returnScope, /range=24h/)
  assert.match(returnScope, /from_ts=2026-12-02T09%3A59%3A00\.000Z/)
  assert.match(returnScope, /as_of_commit_seq=7/)
  assert.match(returnScope, /page=2/)

  // sanitizeThreatReturnQuery drops unsafe raw endpoint/run_id values and conflicting unknown flags
  const sanitized = sanitizeThreatReturnQuery(
    'endpoint=%2Fsecret%3Fq%3D1&run_id=bad%2Frun&category=sql_injection&provider=trained&as_of_commit_seq=7',
  )
  assert.equal(sanitized, 'provider=trained&as_of_commit_seq=7&category=sql_injection')
  assert.equal(
    sanitizeThreatReturnQuery('endpoint=unknown&include_unknown_endpoint=false&provider=all'),
    'provider=all&endpoint=unknown',
  )

  const alertHref = buildAlertDetailHref('alert-manual-attack', returnScope)
  assert.ok(alertHref.startsWith('/threats/alerts/alert-manual-attack?'))

  const requestHref = buildRequestFromAlertHref('request-manual-attack', 'alert-manual-attack', returnScope)
  const parsed = new URL(`http://127.0.0.1${requestHref}`)
  assert.equal(parsed.pathname, '/traffic/requests/request-manual-attack')
  assert.equal(parsed.searchParams.get('fromAlert'), 'alert-manual-attack')
  assert.equal(parsed.searchParams.get('returnScope'), returnScope.slice(1))

  const emptySummary = sampleSummary({ has_saved_traffic: false, total_alerts: 0, categories: [], known_endpoints: [], unknown_endpoint_count: 0 })
  const emptyAlerts = { rows: [], matching_count: 0, page: 1, page_size: 25, total_pages: 0, scope: { from_ts: null, to_ts: null, provider: 'trained', run_id: null }, as_of_commit_seq: 0 }
  assert.equal(threatViewOutcome(emptySummary, emptyAlerts, false), 'empty')
  assert.equal(threatViewOutcome({ ...emptySummary, has_saved_traffic: true }, emptyAlerts, false), 'no-alerts')
  assert.equal(threatViewOutcome({ ...emptySummary, has_saved_traffic: true }, emptyAlerts, true), 'filtered-empty')
  assert.equal(threatViewOutcome(sampleSummary(), { ...emptyAlerts, matching_count: 1, rows: [sampleAlertRow()] }, true), 'ready')
})

async function startBackend(t, origin) {
  const dir = await mkdtemp(join(tmpdir(), 'prism-threats-'))
  const env = {
    ...process.env,
    PRISM_ALLOWED_ORIGIN: origin,
    PRISM_DB_PATH: join(dir, 'test.sqlite3'),
    PRISM_BUNDLE_DIR: join(dir, 'bundle'),
    PRISM_SAMPLES_DIR: join(dir, 'samples'),
    PRISM_ALLOW_MOCKS: 'true',
  }
  delete env.PRISM_INSTALL_DIR
  const serve = `
import socket
import sys
from dataclasses import replace
import uvicorn
from backend.main import create_app, load_settings

with socket.socket() as listener:
    listener.bind(('127.0.0.1', 0))
    listener.listen()
    host, port = listener.getsockname()
    settings = replace(load_settings(), host=host, port=port)
    print(f'Prism API at http://{host}:{port}', file=sys.stderr, flush=True)
    app = create_app(settings)
    uvicorn.Server(uvicorn.Config(app, access_log=False, use_colors=False)).run(sockets=[listener])
`

  const child = spawn(process.env.PRISM_TEST_PYTHON ?? 'python', ['-c', serve], {
    cwd: new URL('../../', import.meta.url),
    env,
    stdio: ['ignore', 'ignore', 'pipe'],
  })
  const closed = new Promise((resolve) => child.once('close', resolve))
  t.after(async () => {
    child.kill()
    await closed
    await rm(dir, { recursive: true, force: true })
  })

  return new Promise((resolve, reject) => {
    const lines = createInterface({ input: child.stderr })
    child.once('error', reject)
    let output = ''
    let address
    const timer = setTimeout(() => reject(new Error(`FastAPI did not start\n${output}`)), 15_000)
    lines.on('line', (line) => {
      output += `${line}\n`
      const bound = line.match(/^Prism API at (http:\/\/127\.0\.0\.1:\d+)$/)
      if (bound) address = bound[1]
      if (address && line.includes('Application startup complete.')) {
        clearTimeout(timer)
        resolve(address)
      }
    })
    closed.then((code) => {
      clearTimeout(timer)
      reject(new Error(`FastAPI exited with status ${code}\n${output}`))
    })
  })
}

test('traces threat summary drill-downs, pins alert paging across new commits, and resolves exact request despite opposing History filters', { timeout: 90_000 }, async (t) => {
  let handler
  const dashboard = createServer((req, res) => handler(req, res))
  dashboard.listen(0, '127.0.0.1')
  await once(dashboard, 'listening')
  t.after(() => new Promise((resolve) => dashboard.close(resolve)))
  const { port } = dashboard.address()
  const origin = `http://127.0.0.1:${port}`
  process.env.PRISM_ALLOWED_ORIGIN = origin
  process.env.PRISM_BACKEND_URL = await startBackend(t, origin)
  const app = next({ dev: true, webpack: true, hostname: '127.0.0.1', port })
  handler = app.getRequestHandler()
  t.after(() => app.close())
  await app.prepare()

  async function getJson(path, expectedStatus = 200) {
    const response = await fetch(`${origin}${path}`, { cache: 'no-store' })
    const payload = await response.json()
    assert.equal(response.status, expectedStatus, JSON.stringify(payload))
    assert.equal(response.headers.get('cache-control'), 'no-store')
    return payload
  }

  async function postJson(path, body, expectedStatus = 200) {
    const response = await fetch(`${origin}${path}`, {
      method: 'POST',
      headers: { Origin: origin, 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    })
    const payload = await response.json()
    assert.equal(response.status, expectedStatus, JSON.stringify(payload))
    assert.equal(response.headers.get('cache-control'), 'no-store')
    return payload
  }

  // 1. Empty store
  const emptySummary = await getJson('/api/v1/threats/summary')
  assert.equal(emptySummary.has_saved_traffic, false)
  assert.equal(emptySummary.total_alerts, 0)
  assert.equal(emptySummary.as_of_commit_seq, 0)

  const emptyAlerts = await getJson('/api/v1/alerts')
  assert.equal(emptyAlerts.matching_count, 0)
  assert.equal(emptyAlerts.total_pages, 0)

  // 2. Commit normal and malicious predictions across known and unknown endpoints
  const normalSave = await postJson('/api/v1/predictions', {
    model_id: 'logistic_regression',
    request_text: 'GET /health HTTP/1.1\r\nHost: local.test',
  })
  assert.equal(normalSave.classification, 'normal')

  const knownOne = await postJson('/api/v1/predictions', {
    model_id: 'logistic_regression',
    request_text: 'GET /admin?q=1 HTTP/1.1\r\nHost: local.test',
  })
  const knownTwo = await postJson('/api/v1/predictions', {
    model_id: 'decision_tree',
    request_text: 'GET /admin?q=1 HTTP/1.1\r\nHost: local.test\r\nX-Case: 4',
  })
  const knownLogin = await postJson('/api/v1/predictions', {
    model_id: 'ann',
    request_text: 'POST /login?step=1 HTTP/1.1\r\nHost: local.test',
  })
  const unknownOneText = 'inert unknown payload a'
  const unknownOne = await postJson('/api/v1/predictions', {
    model_id: 'logistic_regression',
    request_text: unknownOneText,
  })
  const unknownTwo = await postJson('/api/v1/predictions', {
    model_id: 'decision_tree',
    request_text: 'inert unknown payload e',
  })
  for (const saved of [knownOne, knownTwo, knownLogin, unknownOne, unknownTwo]) {
    assert.equal(saved.classification, 'malicious')
    assert.equal(saved.save_receipt.save_status, 'saved')
    assert.ok(saved.save_receipt.alert_id)
  }

  // 3. Summary drill-downs reproduce exact counts using summary-provided selectors, provider, and cutoff
  const summary = await getJson('/api/v1/threats/summary')
  assert.equal(summary.has_saved_traffic, true)
  assert.equal(summary.total_alerts, 5)
  assert.equal(summary.unknown_endpoint_count, 2)
  assert.equal(summary.as_of_commit_seq, 6)
  assert.equal(summary.scope.provider, 'mock')

  // Time bin drill-down
  assert.ok(summary.timeline.bins.length >= 1)
  const firstBin = summary.timeline.bins.find((bin) => bin.count > 0)
  assert.ok(firstBin)
  const binAlerts = await getJson(`/api/v1/alerts${buildThreatQueryString(filterToScopeState(firstBin.alert_filter))}`)
  assert.equal(binAlerts.matching_count, firstBin.count)
  assert.equal(binAlerts.as_of_commit_seq, summary.as_of_commit_seq)

  // Category drill-down
  const firstCategory = summary.categories[0]
  assert.ok(firstCategory)
  const categoryAlerts = await getJson(`/api/v1/alerts${buildThreatQueryString(filterToScopeState(firstCategory.alert_filter))}`)
  assert.equal(categoryAlerts.matching_count, firstCategory.count)

  // Known endpoint drill-down (/admin?q=1 has 2 alerts)
  const adminEndpoint = summary.known_endpoints.find((entry) => entry.endpoint === '/admin?q=1')
  assert.ok(adminEndpoint)
  assert.equal(adminEndpoint.count, 2)
  const adminAlerts = await getJson(`/api/v1/alerts${buildThreatQueryString(filterToScopeState(adminEndpoint.alert_filter))}`)
  assert.equal(adminAlerts.matching_count, 2)
  assert.ok(adminAlerts.rows.every((row) => row.endpoint === '/admin?q=1'))

  // Unknown endpoint drill-down + pinned paging during new commit
  assert.ok(summary.unknown_endpoint_filter)
  const unknownScope = filterToScopeState(summary.unknown_endpoint_filter)
  const unknownPage1 = await getJson(`/api/v1/alerts${buildThreatQueryString({ ...unknownScope, page: 1, pageSize: 1 })}`)
  assert.equal(unknownPage1.matching_count, 2)
  assert.equal(unknownPage1.total_pages, 2)
  assert.equal(unknownPage1.rows.length, 1)
  assert.equal(unknownPage1.rows[0].endpoint, null)
  assert.equal(unknownPage1.as_of_commit_seq, 6)

  // Commit another unknown-endpoint malicious prediction while Page 1 is held
  const lateUnknown = await postJson('/api/v1/predictions', {
    model_id: 'ann',
    request_text: 'inert unknown payload g',
  })
  assert.equal(lateUnknown.classification, 'malicious')

  // Paging with pinned cutoff + provider preserves exact snapshot (matching_count stays 2, no duplicate/shift)
  const unknownPage2 = await getJson(`/api/v1/alerts${buildThreatQueryString({ ...unknownScope, page: 2, pageSize: 1 })}`)
  assert.equal(unknownPage2.matching_count, 2)
  assert.equal(unknownPage2.as_of_commit_seq, 6)
  assert.equal(unknownPage2.rows.length, 1)
  assert.notEqual(unknownPage2.rows[0].alert_id, unknownPage1.rows[0].alert_id)
  assert.notEqual(unknownPage2.rows[0].alert_id, lateUnknown.save_receipt.alert_id)

  // Refresh without cutoff sees all 6 alerts
  const refreshedSummary = await getJson('/api/v1/threats/summary')
  assert.equal(refreshedSummary.total_alerts, 6)
  assert.equal(refreshedSummary.as_of_commit_seq, 7)

  // 4. Open alert by ID and follow its exact saved request ID despite opposing History filters
  const opposingHistory = await postJson('/api/v1/requests/query', {
    mode: 'bulk',
    verdict: 'normal',
  })
  assert.equal(opposingHistory.matching_count, 0)

  const targetAlertId = unknownOne.save_receipt.alert_id
  const targetRequestId = unknownOne.save_receipt.request_id
  const alertDetail = await getJson(`/api/v1/alerts/${encodeURIComponent(targetAlertId)}`)
  assert.equal(alertDetail.summary.alert_id, targetAlertId)
  assert.equal(alertDetail.summary.request_id, targetRequestId)
  assert.equal(alertDetail.request_availability, 'available')
  assert.equal(alertDetail.request.request_id, targetRequestId)

  const requestDetail = await getJson(`/api/v1/requests/${encodeURIComponent(alertDetail.summary.request_id)}`)
  assert.equal(requestDetail.summary.request_id, targetRequestId)
  assert.equal(requestDetail.request_text, unknownOneText)
  assert.equal(requestDetail.alert_id, targetAlertId)

  // Missing alert returns 404 RECORD_NOT_FOUND
  const missingAlert = await getJson('/api/v1/alerts/missing-alert-id', 404)
  assert.equal(missingAlert.error.code, 'RECORD_NOT_FOUND')

  // Safe error omits raw endpoint value
  const safeError = await getJson('/api/v1/alerts?endpoint=%2FPRIVATE_ENDPOINT_CANARY', 422)
  assert.equal(safeError.error.code, 'INVALID_INPUT')
  assert.doesNotMatch(JSON.stringify(safeError), /PRIVATE_ENDPOINT_CANARY/)

  // 5. Dashboard SSR routes render cleanly
  for (const pagePath of [
    '/threats',
    '/threats?provider=mock&as_of_commit_seq=6&endpoint=unknown',
    `/threats/alerts/${encodeURIComponent(targetAlertId)}?provider=mock&as_of_commit_seq=6`,
    '/threats/alerts/missing-alert-id',
    `/traffic/requests/${encodeURIComponent(targetRequestId)}?fromAlert=${encodeURIComponent(targetAlertId)}&returnScope=provider%3Dmock%26as_of_commit_seq%3D6`,
  ]) {
    const htmlRes = await fetch(`${origin}${pagePath}`)
    assert.equal(htmlRes.status, 200, pagePath)
    const html = await htmlRes.text()
    assert.match(html, /Threat Analysis|Alert detail|Alert not found|Request detail/)
  }
})
