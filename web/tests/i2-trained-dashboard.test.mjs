import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { existsSync } from 'node:fs'
import { mkdtemp, readFile, rm } from 'node:fs/promises'
import { createServer } from 'node:http'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { createInterface } from 'node:readline'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'
import next from 'next'

const python = process.env.PRISM_TEST_PYTHON ?? 'python'
const worktreeRoot = fileURLToPath(new URL('../../', import.meta.url))

function findQualifiedInstall() {
  const candidates = [
    process.env.PRISM_INSTALL_DIR,
    resolve(worktreeRoot, 'ML/runs/m7-200-wamm-install'),
    resolve(worktreeRoot, '../../ML/runs/m7-200-wamm-install'),
  ].filter(Boolean)
  for (const candidate of candidates) {
    if (existsSync(join(candidate, 'current'))) return candidate
  }
  return null
}

async function startBackend(t, { origin, dbPath, installDir }) {
  const env = {
    ...process.env,
    PRISM_ALLOWED_ORIGIN: origin,
    PRISM_DB_PATH: dbPath,
    PRISM_INSTALL_DIR: installDir,
    PRISM_ALLOW_MOCKS: 'false',
    OPENBLAS_NUM_THREADS: '1',
  }
  delete env.PRISM_BUNDLE_DIR
  delete env.PRISM_SAMPLES_DIR

  const serve = `
import socket, sys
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
  const child = spawn(python, ['-c', serve], {
    cwd: worktreeRoot,
    env,
    stdio: ['ignore', 'ignore', 'pipe'],
  })
  const closed = new Promise((resolveClose) => child.once('close', resolveClose))
  const stop = async () => {
    if (child.exitCode === null) {
      child.kill()
      await closed
    }
  }
  t.after(stop)

  const address = await new Promise((resolveAddr, rejectAddr) => {
    const lines = createInterface({ input: child.stderr })
    child.once('error', rejectAddr)
    let output = ''
    let boundAddress
    const timer = setTimeout(() => rejectAddr(new Error(`FastAPI did not start\n${output}`)), 20_000)
    lines.on('line', (line) => {
      output += `${line}\n`
      const bound = line.match(/^Prism API at (http:\/\/127\.0\.0\.1:\d+)$/)
      if (bound) boundAddress = bound[1]
      if (boundAddress && line.includes('Application startup complete.')) {
        clearTimeout(timer)
        resolveAddr(boundAddress)
      }
    })
    closed.then((code) => {
      clearTimeout(timer)
      rejectAddr(new Error(`FastAPI exited with status ${code}\n${output}`))
    })
  })

  return { address, stop, child, closed }
}

const EXPECTED_REVISIONS = {
  logistic_regression: 'sha256:9a1ccf5277b52511106e76bf66ae0485e04f08cffc60219b06266f0498197532',
  decision_tree: 'sha256:9728e8bf5964f2c7ef30596e6264107940803bad07961f9ae9968688ae63801c',
  ann: 'sha256:e634603bc62b8de163b5fd49106b8b629df599a48cc6406a1a76fb5b6e32c3a8',
}

test('I2.12 integrated trained-installation verification across all modes, pages, downloads, and restart recovery', { timeout: 180_000 }, async (t) => {
  const installDir = findQualifiedInstall()
  if (!installDir) {
    t.skip('I1-qualified WAMM installation not present at ML/runs/m7-200-wamm-install')
    return
  }

  const generationId = (await readFile(join(installDir, 'current'), 'utf8')).trim()
  const generationRoot = join(installDir, 'generations', generationId)
  const parityFixtures = JSON.parse(await readFile(join(generationRoot, 'bundle_v1/evidence/parity_fixtures.json'), 'utf8'))
  const benchmarkDisk = JSON.parse(await readFile(join(generationRoot, 'bundle_v1/benchmark.json'), 'utf8'))
  const diskFilesById = new Map(benchmarkDisk.files.map((entry) => [entry.file_id, entry.relative_path]))
  const demoCsvBytes = await readFile(join(generationRoot, 'samples/demo_bulk.csv'))

  const dir = await mkdtemp(join(tmpdir(), 'prism-i2-trained-'))
  t.after(() => rm(dir, { recursive: true, force: true }))
  const dbPath = join(dir, 'prism.sqlite3')

  let origin = ''
  let backendUrl = ''
  const app = next({ dev: true, dir: fileURLToPath(new URL('../', import.meta.url)), hostname: '127.0.0.1', port: 0 })
  const handle = app.getRequestHandler()
  await app.prepare()
  const server = createServer((req, res) => {
    process.env.PRISM_ALLOWED_ORIGIN = origin
    process.env.PRISM_BACKEND_URL = backendUrl
    void handle(req, res)
  })
  await new Promise((resolveListen) => server.listen(0, '127.0.0.1', resolveListen))
  t.after(async () => {
    await app.close()
    await new Promise((resolveClose) => server.close(resolveClose))
  })
  const address = server.address()
  assert.ok(address && typeof address === 'object')
  origin = `http://127.0.0.1:${address.port}`
  process.env.PRISM_ALLOWED_ORIGIN = origin

  let backend = await startBackend(t, { origin, dbPath, installDir })
  backendUrl = backend.address
  process.env.PRISM_BACKEND_URL = backendUrl

  const getJson = async (path, expectedStatus = 200) => {
    const res = await fetch(`${origin}${path}`)
    const data = await res.json()
    assert.equal(res.status, expectedStatus, `${path} -> ${res.status}: ${JSON.stringify(data)}`)
    assert.equal(res.headers.get('cache-control'), 'no-store')
    return data
  }

  const postJson = async (path, body, expectedStatus = 200) => {
    const res = await fetch(`${origin}${path}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Origin: origin },
      body: JSON.stringify(body),
    })
    const data = await res.json()
    assert.equal(res.status, expectedStatus, `${path} -> ${res.status}: ${JSON.stringify(data)}`)
    assert.equal(res.headers.get('cache-control'), 'no-store')
    return data
  }

  const validateCsv = async (fileName, body, contentType = 'text/csv; charset=utf-8') => {
    const headers = { 'Content-Type': contentType, Origin: origin }
    if (contentType.startsWith('text/csv')) headers['X-Prism-File-Name'] = fileName
    const res = await fetch(`${origin}/api/v1/bulk/validate`, {
      method: 'POST',
      headers,
      body,
    })
    const data = await res.json()
    assert.equal(res.headers.get('cache-control'), 'no-store')
    return { status: res.status, data }
  }

  const waitForBulkRun = async (initialRun) => {
    let current = initialRun
    for (let i = 0; i < 40 && (current.state === 'starting' || current.state === 'running'); i += 1) {
      await new Promise((r) => setTimeout(r, 200))
      current = await getJson(`/api/v1/runs/bulk/${encodeURIComponent(initialRun.run_id)}?page=1&page_size=50`)
    }
    return current
  }

  // 1. Origin / Host boundary checks
  const badOriginRes = await fetch(`${origin}/api/v1/requests/query`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Origin: 'http://127.0.0.1:9999' },
    body: '{}',
  })
  assert.equal(badOriginRes.status, 403)
  assert.equal((await badOriginRes.json()).error.code, 'ORIGIN_FORBIDDEN')

  // 2. Trained model discovery and readiness
  const modelsBody = await getJson('/api/v1/models')
  assert.equal(modelsBody.models.length, 3)
  for (const model of modelsBody.models) {
    assert.equal(model.status, 'ready')
    assert.equal(model.source, 'trained')
    assert.equal(model.model_version, EXPECTED_REVISIONS[model.model_id])
  }
  const readinessBody = await getJson('/api/v1/readiness')
  assert.equal(readinessBody.service.status, 'ready')
  assert.equal(readinessBody.storage.status, 'ready')
  assert.equal(readinessBody.sample_pack.status, 'ready')
  assert.equal(readinessBody.benchmark_evidence.status, 'ready')

  // 3. Manual Analysis parity across all 3 trained models + dropped-response key recovery + stale revision
  let manualRequestId = ''
  let manualAlertId = ''
  let parityCount = 0
  for (const [fixtureId, fixture] of Object.entries(parityFixtures.fixtures)) {
    for (const [modelId, expected] of Object.entries(fixture.models)) {
      const opKey = `i2-parity-${fixtureId}-${modelId}`
      const pred = await postJson('/api/v1/predictions', {
        operation_key: opKey,
        request_text: fixture.request_text,
        model_id: modelId,
        expected_model_version: EXPECTED_REVISIONS[modelId],
        expected_source: 'trained',
      })
      assert.equal(pred.model_id, modelId)
      assert.equal(pred.model_version, EXPECTED_REVISIONS[modelId])
      assert.equal(pred.source, 'trained')
      assert.equal(pred.class_id, expected.class_id)
      assert.equal(pred.class_label, expected.class_label)
      assert.equal(pred.classification, expected.classification)
      assert.ok(Math.abs(pred.confidence - expected.confidence) <= 1e-6)
      assert.equal(pred.save_receipt.save_status, 'saved')
      parityCount += 1

      // Recover original committed receipt via operation_key and idempotent POST replay (no duplicate commit)
      const op = await getJson(`/api/v1/operations/${opKey}`)
      assert.equal(op.state, 'committed')
      assert.equal(op.result.save_receipt.request_id, pred.save_receipt.request_id)
      assert.equal(op.result.save_receipt.alert_id, pred.save_receipt.alert_id)
      const replayed = await postJson('/api/v1/predictions', {
        operation_key: opKey,
        request_text: fixture.request_text,
        model_id: modelId,
        expected_model_version: EXPECTED_REVISIONS[modelId],
        expected_source: 'trained',
      })
      assert.equal(replayed.save_receipt.request_id, pred.save_receipt.request_id)

      if (pred.save_receipt.alert_id) {
        manualRequestId = pred.save_receipt.request_id
        manualAlertId = pred.save_receipt.alert_id
      }
    }
  }
  assert.equal(parityCount, 6)
  assert.ok(manualRequestId && manualAlertId)

  const staleRes = await postJson('/api/v1/predictions', {
    operation_key: 'i2-stale-revision-check',
    request_text: 'GET / HTTP/1.1\r\nHost: demo.local\r\n\r\n',
    model_id: 'logistic_regression',
    expected_model_version: 'sha256:stale-revision',
    expected_source: 'trained',
  }, 409)
  assert.equal(staleRes.error.code, 'MODEL_REVISION_MISMATCH')

  // 4. Simulation + operation_key recovery + Live Stream cursor catch-up + mid-run restart recovery
  const simPayload = {
    operation_key: 'i2-sim-start-1',
    model_id: 'logistic_regression',
    expected_model_version: EXPECTED_REVISIONS.logistic_regression,
    expected_source: 'trained',
    requests_per_second: 0.5,
  }
  const simStart = await postJson('/api/v1/runs/simulation', simPayload, 201)
  assert.equal(simStart.source, 'trained')
  const simOp = await getJson('/api/v1/operations/i2-sim-start-1')
  assert.equal(simOp.kind, 'simulation_start')
  assert.equal(simOp.state, 'committed')
  assert.equal(simOp.result.run_id, simStart.run_id)
  const simReplay = await postJson('/api/v1/runs/simulation', simPayload, 200)
  assert.equal(simReplay.run_id, simStart.run_id)

  // Wait for 1st save, bootstrap cursor, wait for 2nd save while paused, verify count_only=true
  let bootstrap = null
  for (let i = 0; i < 40; i += 1) {
    bootstrap = await getJson(`/api/v1/traffic/live?run_id=${encodeURIComponent(simStart.run_id)}&limit=1`)
    if (bootstrap.rows.length === 1) break
    await new Promise((r) => setTimeout(r, 200))
  }
  assert.ok(bootstrap && bootstrap.rows.length === 1)
  const cursorAfter1 = bootstrap.next_commit_seq

  for (let i = 0; i < 40; i += 1) {
    const simStatus = await getJson(`/api/v1/runs/simulation/${encodeURIComponent(simStart.run_id)}`)
    if (simStatus.saved_count >= 2) break
    await new Promise((r) => setTimeout(r, 200))
  }
  const countOnly = await getJson(`/api/v1/traffic/live?run_id=${encodeURIComponent(simStart.run_id)}&after_commit_seq=${cursorAfter1}&count_only=true`)
  assert.ok(countOnly.waiting_count >= 1)

  // Kill FastAPI mid-run, restart against same SQLite, verify interrupted + preserved committed records
  await backend.stop()
  backend = await startBackend(t, { origin, dbPath, installDir })
  backendUrl = backend.address
  process.env.PRISM_BACKEND_URL = backendUrl

  const interrupted = await getJson('/api/v1/runs/simulation/current')
  assert.equal(interrupted.run_id, simStart.run_id)
  assert.equal(interrupted.state, 'interrupted')
  assert.ok(interrupted.saved_count >= 2 && interrupted.saved_count < interrupted.sample_count)

  // Catch-up from cursorAfter1 without missing/duplicate rows
  const catchUp = await getJson(`/api/v1/traffic/live?run_id=${encodeURIComponent(simStart.run_id)}&after_commit_seq=${cursorAfter1}&limit=20`)
  const seenIds = new Set(bootstrap.rows.map((r) => r.request_id))
  for (const row of catchUp.rows) {
    assert.equal(seenIds.has(row.request_id), false)
    seenIds.add(row.request_id)
  }
  assert.equal(seenIds.size, interrupted.saved_count)

  // 5. Bulk CSV staging (5 MiB, 1,000-row, 64 KiB request limits, multipart, demo_bulk.csv), runs, and recovery
  const maxBytes = 5 * 1024 * 1024
  const csvHeader = Buffer.from('Full_HTTP_Request\n', 'utf8')
  const rowCount = 100
  const remaining = maxBytes - csvHeader.length
  const baseRowSize = Math.floor(remaining / rowCount)
  const extra = remaining % rowCount
  const rows = []
  for (let i = 0; i < rowCount; i += 1) {
    const targetLen = baseRowSize + (i < extra ? 1 : 0)
    const padLen = targetLen - 'GET / HTTP/1.1\n'.length
    rows.push(`GET /${'a'.repeat(padLen)} HTTP/1.1\n`)
  }
  const exactLimitCsv = Buffer.concat([csvHeader, Buffer.from(rows.join(''), 'utf8')])
  assert.equal(exactLimitCsv.length, maxBytes)
  assert.equal((await validateCsv('exact-5mib.csv', exactLimitCsv)).status, 200)
  assert.equal((await validateCsv('over-5mib.csv', Buffer.concat([exactLimitCsv, Buffer.from('x', 'utf8')]))).status, 413)

  const exactRecordsCsv = Buffer.concat([
    Buffer.from('Full_HTTP_Request\r\n"GET /demo HTTP/1.1\r\nX-Note: multiline"\r\n', 'utf8'),
    Buffer.from('\r\n'.repeat(999), 'utf8'),
  ])
  const exactRecordsRes = await validateCsv('exact-1000.csv', exactRecordsCsv)
  assert.equal(exactRecordsRes.status, 200)
  assert.equal(exactRecordsRes.data.data_records, 1000)
  assert.equal(exactRecordsRes.data.usable_records, 1)
  const overRecordsRes = await validateCsv('over-1000.csv', Buffer.concat([exactRecordsCsv, Buffer.from('\r\n', 'utf8')]))
  assert.equal(overRecordsRes.status, 413)
  assert.equal(overRecordsRes.data.error.code, 'PAYLOAD_TOO_LARGE')

  const exactReqUtf8 = Buffer.from('é'.repeat(32_768), 'utf8')
  const rowSizeCsv = Buffer.concat([
    Buffer.from('Full_HTTP_Request\n"', 'utf8'),
    exactReqUtf8,
    Buffer.from('"\n"', 'utf8'),
    exactReqUtf8,
    Buffer.from('x"\nGET /later HTTP/1.1\n', 'utf8'),
  ])
  const rowSizeRes = await validateCsv('row-limit.csv', rowSizeCsv)
  assert.equal(rowSizeRes.status, 200)
  assert.equal(rowSizeRes.data.usable_records, 2)
  assert.deepEqual(rowSizeRes.data.rejections, [{ record_number: 3, reason: 'request_too_large' }])

  const mixedRejectCsv = Buffer.from('Full_HTTP_Request,Label\n"GET /ok HTTP/1.1\nHost: demo.local\n",normal\n"",normal\n"GET /unk HTTP/1.1",unknown_cls\n', 'utf8')
  const mixedRes = await validateCsv('mixed.csv', mixedRejectCsv)
  assert.equal(mixedRes.status, 200)
  assert.equal(mixedRes.data.data_records, 3)
  assert.equal(mixedRes.data.usable_records, 2)
  assert.equal(mixedRes.data.rejected_records, 1)
  assert.equal(mixedRes.data.rejections[0].record_number, 3)
  assert.equal(mixedRes.data.label_coverage.eligible_count, 1)
  assert.equal(mixedRes.data.label_coverage.unrecognized_count, 1)

  const boundary = 'prism-i2-multipart'
  const multipartBody = Buffer.concat([
    Buffer.from(`--${boundary}\r\nContent-Disposition: form-data; name="file"; filename="demo_bulk.csv"\r\nContent-Type: text/csv\r\n\r\n`),
    demoCsvBytes,
    Buffer.from(`\r\n--${boundary}--\r\n`),
  ])
  const { status: stageStatus, data: staged } = await validateCsv('demo_bulk.csv', multipartBody, `multipart/form-data; boundary=${boundary}`)
  assert.equal(stageStatus, 200)
  assert.equal(staged.usable_records, 9)
  assert.equal(staged.rejected_records, 0)
  assert.equal(staged.label_coverage.eligible_count, 9)

  const bulkStart = await postJson('/api/v1/runs/bulk', {
    operation_key: 'i2-bulk-start-1',
    staging_id: staged.staging_id,
    model_id: 'decision_tree',
    expected_model_version: EXPECTED_REVISIONS.decision_tree,
    expected_source: 'trained',
  }, 201)
  const bulkOp = await getJson('/api/v1/operations/i2-bulk-start-1')
  assert.equal(bulkOp.state, 'committed')
  assert.equal(bulkOp.result.run_id, bulkStart.run_id)

  const bulkDone = await waitForBulkRun(bulkStart)
  assert.equal(bulkDone.state, 'completed')
  assert.equal(bulkDone.counts.saved, 9)
  assert.equal(bulkDone.evaluation.eligible_for_evaluation, 9)
  assert.ok(typeof bulkDone.evaluation.macro_f1 === 'number')

  // Unlabeled CSV run yields null evaluation (N/A)
  const unlabeledCsv = Buffer.from('Full_HTTP_Request\n"GET /health HTTP/1.1\nHost: demo.local\n\n"\n', 'utf8')
  const { status: unlabeledStatus, data: unlabeledStage } = await validateCsv('unlabeled.csv', unlabeledCsv)
  assert.equal(unlabeledStatus, 200)
  const unlabeledRun = await postJson('/api/v1/runs/bulk', {
    operation_key: 'i2-bulk-unlabeled-1',
    staging_id: unlabeledStage.staging_id,
    model_id: 'ann',
    expected_model_version: EXPECTED_REVISIONS.ann,
    expected_source: 'trained',
  }, 201)
  const unlabeledDone = await waitForBulkRun(unlabeledRun)
  assert.equal(unlabeledDone.state, 'completed')
  assert.equal(unlabeledDone.evaluation.eligible_for_evaluation, 0)
  assert.equal(unlabeledDone.evaluation.accuracy, null)
  assert.equal(unlabeledDone.evaluation.macro_f1, null)

  // 6. Overview, Pinned History, Threat Summary & exact Alert-to-Request trace under opposing History filters
  const overview = await getJson('/api/v1/overview?selected_model_id=decision_tree')
  assert.equal(overview.benchmark.status, 'available')
  assert.equal(overview.benchmark.data.model_version, EXPECTED_REVISIONS.decision_tree)

  const page1 = await postJson('/api/v1/requests/query', { page: 1, page_size: 2 })
  await postJson('/api/v1/predictions', {
    operation_key: 'i2-pin-check-insert',
    request_text: 'GET /after-pin HTTP/1.1\r\nHost: demo.local\r\n\r\n',
    model_id: 'logistic_regression',
    expected_model_version: EXPECTED_REVISIONS.logistic_regression,
    expected_source: 'trained',
  })
  const page2Pinned = await postJson('/api/v1/requests/query', {
    page: 2,
    page_size: 2,
    provider: page1.scope.provider,
    as_of_commit_seq: page1.as_of_commit_seq,
  })
  assert.equal(page2Pinned.matching_count, page1.matching_count)
  assert.equal(page2Pinned.as_of_commit_seq, page1.as_of_commit_seq)

  const threatSummary = await getJson('/api/v1/threats/summary')
  const alertsAll = await getJson(`/api/v1/alerts?as_of_commit_seq=${threatSummary.as_of_commit_seq}&provider=${threatSummary.scope.provider}`)
  assert.equal(alertsAll.matching_count, threatSummary.total_alerts)

  // Opposing History filter (verdict: 'normal') excludes the malicious request, yet Alert -> Request Detail resolves it directly
  const opposingHistory = await postJson('/api/v1/requests/query', { verdict: 'normal', mode: 'bulk' })
  assert.equal(opposingHistory.rows.some((r) => r.request_id === manualRequestId), false)
  const alertDetail = await getJson(`/api/v1/alerts/${encodeURIComponent(manualAlertId)}`)
  assert.equal(alertDetail.summary.request_id, manualRequestId)
  const linkedReq = await getJson(`/api/v1/requests/${encodeURIComponent(alertDetail.summary.request_id)}`)
  assert.equal(linkedReq.summary.request_id, manualRequestId)

  // 7. Benchmark & byte-for-byte indexed downloads
  const benchmark = await getJson('/api/v1/benchmark')
  assert.equal(benchmark.bundle_id, 'prism-wamm-v1')
  assert.deepEqual(benchmark.recommendation.recommended_model_ids, ['decision_tree'])
  assert.ok(benchmark.files.length >= 15)
  for (const file of benchmark.files) {
    assert.equal(file.availability, 'available')
    const relPath = diskFilesById.get(file.file_id)
    assert.ok(relPath, `Missing relative_path for ${file.file_id}`)
    const dlRes = await fetch(`${origin}${file.url}`)
    assert.equal(dlRes.status, 200, `${file.file_id} download failed`)
    assert.equal(dlRes.headers.get('cache-control'), 'no-store')
    const actualBytes = Buffer.from(await dlRes.arrayBuffer())
    const expectedBytes = await readFile(join(generationRoot, 'bundle_v1/evidence', relPath))
    assert.equal(
      createHash('sha256').update(actualBytes).digest('hex'),
      createHash('sha256').update(expectedBytes).digest('hex'),
      `SHA-256 mismatch for ${file.file_id}`,
    )
  }

  // 8. All 5 pages & detail routes render HTTP 200 through Next.js
  for (const route of ['/', '/traffic', '/threats', '/testing', '/benchmark', `/traffic/requests/${manualRequestId}`, `/threats/alerts/${manualAlertId}`]) {
    const pageRes = await fetch(`${origin}${route}`)
    assert.equal(pageRes.status, 200, `${route} returned ${pageRes.status}`)
  }

  // 9. Stopping FastAPI yields 502 BACKEND_UNREACHABLE across endpoints
  await backend.stop()
  for (const path of ['/api/v1/models', '/api/v1/overview', '/api/v1/threats/summary', '/api/v1/benchmark']) {
    const downRes = await fetch(`${origin}${path}`)
    assert.equal(downRes.status, 502)
    assert.equal(downRes.headers.get('cache-control'), 'no-store')
    assert.equal((await downRes.json()).error.code, 'BACKEND_UNREACHABLE')
  }
})
