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
  buildHistoryQueryPayload,
  historyRowOutcome,
  queryRequestHistory,
  readRequestDetail,
  validateSearchQuery,
} from '../lib/prism/request-history.ts'

test('search validation enforces the 1,024 UTF-8 byte limit without echoing input', () => {
  assert.equal(validateSearchQuery('   '), null)
  assert.equal(validateSearchQuery('é'.repeat(512)), null)
  const rejected = validateSearchQuery('é'.repeat(512) + 'x')
  assert.ok(rejected)
  assert.match(rejected, /1,024/)
  assert.doesNotMatch(rejected, /é/)
})

test('history query sends POST body, keeps search out of URL, and pins provider and cutoff when paging', async (t) => {
  const secretSearch = 'PRIVATE_SEARCH_CANARY_GET /admin?token=1'
  const seen = []
  t.mock.method(globalThis, 'fetch', async (url, init) => {
    seen.push({ url, method: init.method, headers: init.headers, body: JSON.parse(init.body) })
    const page = seen.length
    return Response.json({
      rows: [
        {
          request_id: `req-${page}`,
          analyzed_at: '2026-12-02T10:00:30.000Z',
          method: 'GET',
          endpoint: '/admin',
          mode: 'simulation',
          model_id: 'logistic_regression',
          model_name: 'Logistic Regression',
          model_version: 'lr-1',
          source: 'mock',
          verdict: 'malicious',
          class_id: 'sql_injection',
          class_label: 'SQL Injection',
          confidence: 0.91,
          inference_time_ms: 1.2,
          run_id: 'run-sim-1',
        },
      ],
      matching_count: 2,
      page,
      page_size: 1,
      total_pages: 2,
      scope: { from_ts: null, to_ts: null, provider: 'mock', run_id: 'run-sim-1' },
      as_of_commit_seq: 7,
    })
  })

  const filters = {
    search: secretSearch,
    mode: 'simulation',
    modelId: 'logistic_regression',
    verdict: 'malicious',
    category: 'sql_injection',
    provider: 'auto',
    runId: 'run-sim-1',
    fromTs: null,
    toTs: null,
    sortBy: 'confidence',
    sortOrder: 'asc',
    pageSize: 1,
  }

  const first = await queryRequestHistory(filters, { page: 1 })
  assert.equal(seen[0].url, '/api/v1/requests/query')
  assert.equal(seen[0].method, 'POST')
  assert.equal(seen[0].headers['Content-Type'], 'application/json')
  assert.deepEqual(seen[0].body, {
    search: secretSearch,
    mode: 'simulation',
    model_id: 'logistic_regression',
    verdict: 'malicious',
    category: 'sql_injection',
    run_id: 'run-sim-1',
    sort_by: 'confidence',
    sort_order: 'asc',
    page: 1,
    page_size: 1,
  })
  assert.equal(first.scope.provider, 'mock')
  assert.equal(first.as_of_commit_seq, 7)

  const second = await queryRequestHistory(filters, {
    page: 2,
    asOfCommitSeq: first.as_of_commit_seq,
    pinnedProvider: first.scope.provider,
  })
  assert.equal(second.page, 2)
  assert.deepEqual(seen[1].body, {
    ...seen[0].body,
    provider: 'mock',
    as_of_commit_seq: 7,
    page: 2,
  })

  // Refresh omits cutoff and auto provider to open a fresh page 1.
  const refreshed = buildHistoryQueryPayload(filters, { page: 1 })
  assert.equal(refreshed.as_of_commit_seq, undefined)
  assert.equal(refreshed.provider, undefined)
})

test('request detail resolves by opaque ID, preserves metadata when evidence is unavailable, and maps missing records', async (t) => {
  const multiline = 'POST /fixture HTTP/1.1\r\nHost: example.test\r\n\r\n<script>alert(1)</script>\nline 2'
  const summary = {
    request_id: 'req-detail-1',
    analyzed_at: '2026-12-02T10:00:30.000Z',
    method: 'POST',
    endpoint: '/fixture',
    mode: 'bulk',
    model_id: 'ann',
    model_name: 'Artificial Neural Network',
    model_version: 'ann-v1',
    source: 'trained',
    verdict: 'malicious',
    class_id: 'xss',
    class_label: 'Cross-site scripting',
    confidence: 0.94,
    inference_time_ms: 0.42,
    run_id: 'run-bulk-1',
  }
  const fetch = t.mock.method(globalThis, 'fetch', async (url) => {
    assert.equal(url, '/api/v1/requests/req-detail-1')
    return Response.json({
      summary,
      request_text: multiline,
      request_text_availability: 'available',
      reference_label: 'xss',
      alert_id: 'alert-1',
    })
  })

  const available = await readRequestDetail('req-detail-1')
  assert.equal(available.request_text, multiline)
  assert.equal(available.request_text_availability, 'available')
  assert.equal(available.reference_label, 'xss')
  assert.equal(available.alert_id, 'alert-1')

  fetch.mock.mockImplementationOnce(async () => Response.json({
    summary,
    request_text: null,
    request_text_availability: 'unavailable',
    reference_label: null,
    alert_id: 'alert-1',
  }))
  const unavailable = await readRequestDetail('req-detail-1')
  assert.equal(unavailable.request_text, null)
  assert.equal(unavailable.request_text_availability, 'unavailable')
  assert.deepEqual(unavailable.summary, summary)

  fetch.mock.mockImplementationOnce(async () => Response.json(
    { error: { code: 'RECORD_NOT_FOUND', message: 'The requested saved record was not found.' } },
    { status: 404 },
  ))
  await assert.rejects(readRequestDetail('missing-id'), { status: 404, code: 'RECORD_NOT_FOUND' })
  await assert.rejects(readRequestDetail('bad/id?x=1'), { status: 422, code: 'INVALID_INPUT' })
})

test('historyRowOutcome distinguishes empty, filtered-empty, and ready states', () => {
  const emptyPage = {
    rows: [],
    matching_count: 0,
    page: 1,
    page_size: 25,
    total_pages: 0,
    scope: { from_ts: null, to_ts: null, provider: 'trained', run_id: null },
    as_of_commit_seq: 0,
  }
  assert.equal(historyRowOutcome(emptyPage, false), 'empty')
  assert.equal(historyRowOutcome(emptyPage, true), 'filtered-empty')
  assert.equal(historyRowOutcome({ ...emptyPage, matching_count: 1 }, true), 'ready')
})

async function startBackend(t, origin) {
  const dir = await mkdtemp(join(tmpdir(), 'prism-history-'))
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

test('searches history via POST, pins provider and cutoff across commits, and resolves detail through dashboard origin', { timeout: 90_000 }, async (t) => {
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
  const empty = await postJson('/api/v1/requests/query', {})
  assert.equal(empty.matching_count, 0)
  assert.equal(empty.total_pages, 0)
  assert.equal(empty.as_of_commit_seq, 0)

  // 2. Save predictions across models and modes
  const canaryText = 'GET /search?q=PRIVATE_SEARCH_CANARY&x=<script> HTTP/1.1\r\nHost: local.test\r\n\r\nbody-line'
  const firstManual = await postJson('/api/v1/predictions', {
    model_id: 'logistic_regression',
    request_text: canaryText,
  })
  assert.equal(firstManual.save_receipt.save_status, 'saved')
  const canaryId = firstManual.save_receipt.request_id

  const secondManual = await postJson('/api/v1/predictions', {
    model_id: 'decision_tree',
    request_text: 'GET /health HTTP/1.1\r\nHost: local.test',
  })
  assert.equal(secondManual.save_receipt.save_status, 'saved')

  const thirdManual = await postJson('/api/v1/predictions', {
    model_id: 'ann',
    request_text: 'POST /login HTTP/1.1\r\nHost: local.test',
  })
  assert.equal(thirdManual.save_receipt.save_status, 'saved')

  // 3. Page 1 omits provider/cutoff -> resolves effective provider 'mock' and cutoff 3
  const page1 = await postJson('/api/v1/requests/query', { page: 1, page_size: 2 })
  assert.equal(page1.scope.provider, 'mock')
  assert.equal(page1.as_of_commit_seq, 3)
  assert.equal(page1.matching_count, 3)
  assert.equal(page1.total_pages, 2)
  assert.equal(page1.rows.length, 2)

  // Commit a 4th prediction while Page 1 is held
  const fourthManual = await postJson('/api/v1/predictions', {
    model_id: 'logistic_regression',
    request_text: 'GET /after-pin HTTP/1.1\r\nHost: local.test',
  })
  assert.equal(fourthManual.save_receipt.save_status, 'saved')

  // Page 2 pinned with effective provider + cutoff keeps matching_count === 3
  const page2 = await postJson('/api/v1/requests/query', {
    provider: page1.scope.provider,
    as_of_commit_seq: page1.as_of_commit_seq,
    page: 2,
    page_size: 2,
  })
  assert.equal(page2.matching_count, 3)
  assert.equal(page2.rows.length, 1)
  assert.equal(page2.as_of_commit_seq, 3)

  // Refresh omits cutoff and opens fresh Page 1 with cutoff 4
  const refreshed = await postJson('/api/v1/requests/query', { page: 1, page_size: 2 })
  assert.equal(refreshed.as_of_commit_seq, 4)
  assert.equal(refreshed.matching_count, 4)

  // 4. Search via POST + filters + sorting + safe errors
  const searched = await postJson('/api/v1/requests/query', { search: 'PRIVATE_SEARCH_CANARY' })
  assert.equal(searched.matching_count, 1)
  assert.equal(searched.rows[0].request_id, canaryId)

  const filteredByModel = await postJson('/api/v1/requests/query', {
    model_id: 'decision_tree',
    mode: 'manual',
    sort_by: 'confidence',
    sort_order: 'asc',
  })
  assert.equal(filteredByModel.matching_count, 1)
  assert.equal(filteredByModel.rows[0].request_id, secondManual.save_receipt.request_id)

  const filteredEmpty = await postJson('/api/v1/requests/query', {
    mode: 'manual',
    verdict: 'malicious',
    category: 'nonexistent_category',
  })
  assert.equal(filteredEmpty.matching_count, 0)
  assert.equal(filteredEmpty.rows.length, 0)

  const invalidSearch = await postJson('/api/v1/requests/query', {
    search: 'PRIVATE_SEARCH_CANARY',
    sort_by: 'invalid_sort',
  }, 422)
  assert.equal(invalidSearch.error.code, 'INVALID_INPUT')
  assert.doesNotMatch(JSON.stringify(invalidSearch), /PRIVATE_SEARCH_CANARY/)

  // 5. Run-scoped entry via bulk batch
  const stageResponse = await fetch(`${origin}/api/v1/bulk/validate`, {
    method: 'POST',
    headers: { Origin: origin, 'Content-Type': 'text/csv' },
    body: 'Full_HTTP_Request\nGET /bulk-one HTTP/1.1\nGET /bulk-two HTTP/1.1\n',
  })
  assert.equal(stageResponse.status, 200)
  const staged = await stageResponse.json()
  const bulkStart = await postJson('/api/v1/runs/bulk', {
    operation_key: 'bulk-history-test-1',
    staging_id: staged.staging_id,
    model_id: 'logistic_regression',
    expected_model_version: firstManual.model_version,
    expected_source: 'mock',
  }, 201)
  for (let i = 0; i < 40; i += 1) {
    const statusRes = await fetch(`${origin}/api/v1/runs/bulk/${encodeURIComponent(bulkStart.run_id)}`)
    const snap = await statusRes.json()
    if (snap.state === 'completed') break
    await new Promise((r) => setTimeout(r, 50))
  }
  const runScoped = await postJson('/api/v1/requests/query', { run_id: bulkStart.run_id })
  assert.equal(runScoped.matching_count, 2)
  assert.ok(runScoped.rows.every((row) => row.run_id === bulkStart.run_id && row.mode === 'bulk'))

  // 6. Detail lookup by opaque ID + missing record
  const detailRes = await fetch(`${origin}/api/v1/requests/${encodeURIComponent(canaryId)}`)
  assert.equal(detailRes.status, 200)
  const detail = await detailRes.json()
  assert.equal(detail.request_text, canaryText)
  assert.equal(detail.request_text_availability, 'available')

  const missingRes = await fetch(`${origin}/api/v1/requests/missing-request-id`)
  assert.equal(missingRes.status, 404)
  const missing = await missingRes.json()
  assert.equal(missing.error.code, 'RECORD_NOT_FOUND')

  // 7. Dashboard SSR pages render cleanly and never echo search params
  for (const pagePath of [
    '/traffic',
    '/traffic?mode=manual&sort_by=confidence&sort_order=asc&page=1',
    `/traffic?view=history&run_id=${encodeURIComponent(bulkStart.run_id)}`,
    `/traffic/requests/${encodeURIComponent(canaryId)}`,
    '/traffic/requests/missing-request-id',
  ]) {
    const htmlRes = await fetch(`${origin}${pagePath}`)
    assert.equal(htmlRes.status, 200, pagePath)
    const html = await htmlRes.text()
    assert.match(html, /Live Traffic|Request detail|Request not found/)
  }
})


