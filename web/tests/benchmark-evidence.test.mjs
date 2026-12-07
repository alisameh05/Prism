import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { readFileSync } from 'node:fs'
import { mkdtemp, rm, unlink } from 'node:fs/promises'
import { createServer } from 'node:http'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { createInterface } from 'node:readline'
import { test } from 'node:test'
import next from 'next'
import {
  BenchmarkApiError,
  deriveBenchmarkView,
  downloadEvidenceFile,
  fetchBenchmarkSnapshot,
} from '../lib/prism/benchmark-service.ts'

const b7Examples = JSON.parse(
  readFileSync(new URL('../../docs/examples/b7-api-v1.json', import.meta.url), 'utf8'),
)

function findExample(examples, path) {
  const match = examples.find((entry) => entry.path === path)
  assert.ok(match, `Missing B7 example for ${path}`)
  return match
}

test('fetchBenchmarkSnapshot reads /api/v1/benchmark without caching and surfaces 503/502 safely', async (t) => {
  const payload = b7Examples.current[0].body
  const fetchMock = t.mock.method(globalThis, 'fetch', async (url, init) => {
    assert.equal(url, '/api/v1/benchmark')
    assert.equal(init.cache, 'no-store')
    return Response.json(payload)
  })

  const snapshot = await fetchBenchmarkSnapshot()
  assert.equal(snapshot.bundle_id, 'b7-synthetic-v1')
  assert.equal(snapshot.evidence_is_current, true)
  assert.equal(fetchMock.mock.callCount(), 1)

  const unavailablePayload = b7Examples.unavailable[0].body
  fetchMock.mock.mockImplementation(async () => Response.json(unavailablePayload, { status: 503 }))
  await assert.rejects(
    fetchBenchmarkSnapshot(),
    (error) => error instanceof BenchmarkApiError && error.status === 503 && error.code === 'EVIDENCE_UNAVAILABLE',
  )

  fetchMock.mock.mockImplementation(async () =>
    Response.json({ error: { code: 'BACKEND_UNREACHABLE', message: 'Start or restart the local Prism API.' } }, { status: 502 }),
  )
  await assert.rejects(
    fetchBenchmarkSnapshot(),
    (error) => error instanceof BenchmarkApiError && error.status === 502 && error.code === 'BACKEND_UNREACHABLE',
  )

  fetchMock.mock.mockImplementation(async () => Response.json({ bundle_id: 'incomplete' }))
  await assert.rejects(fetchBenchmarkSnapshot(), /Invalid benchmark response/)
})

test('deriveBenchmarkView distinguishes current, tied, historical, partial, and identity-only B7 scenarios', () => {
  const current = deriveBenchmarkView(b7Examples.current[0].body)
  assert.equal(current.evidenceStatus, 'current')
  assert.equal(current.recommendation.available, true)
  assert.deepEqual(current.recommendation.recommendedModelIds, ['logistic_regression'])
  assert.equal(current.recommendation.isTie, false)
  assert.equal(current.heldOutComparison.status, 'current')
  assert.equal(current.heldOutComparison.chartComparable, true)
  assert.equal(current.models.logistic_regression.validation?.metric_reasons.inference_latency_ms?.code, 'NO_TIMING_SAMPLES')
  assert.equal(current.models.ann.heldOut?.result?.per_class?.[1].metric_reasons.precision?.code, 'UNDEFINED_METRIC')
  assert.equal(current.experiments.records.length, 1)
  assert.equal(current.datasetPreparation.status, 'current')
  assert.equal(current.files.length, 2)

  const tied = deriveBenchmarkView(b7Examples.tied[0].body)
  assert.equal(tied.recommendation.available, true)
  assert.equal(tied.recommendation.isTie, true)
  assert.deepEqual(tied.recommendation.recommendedModelIds, ['logistic_regression', 'decision_tree'])

  const historical = deriveBenchmarkView(b7Examples.historical[0].body)
  assert.equal(historical.evidenceStatus, 'historical')
  assert.equal(historical.recommendation.available, false)
  assert.deepEqual(historical.recommendation.recommendedModelIds, [])
  assert.equal(historical.recommendation.reason?.code, 'BENCHMARK_IDENTITY_MISMATCH')
  assert.equal(historical.heldOutComparison.status, 'historical')
  assert.equal(historical.heldOutComparison.chartComparable, false)
  assert.equal(historical.models.decision_tree.status.evidence_is_current, false)
  assert.equal(historical.models.decision_tree.status.installed_revision, 'b7-tree-v1')
  assert.equal(historical.models.decision_tree.status.evidence_revision, 'b7-tree-v0')
  assert.equal(historical.models.decision_tree.computational.status, 'historical')

  const partial = deriveBenchmarkView(b7Examples.partial[0].body)
  assert.equal(partial.recommendation.available, true)
  assert.equal(partial.heldOutComparison.status, 'unavailable')
  assert.equal(partial.heldOutComparison.chartComparable, false)
  assert.equal(partial.heldOutComparison.reason?.code, 'HELD_OUT_DETAIL_UNAVAILABLE')
  assert.ok(partial.models.decision_tree.heldOut?.result?.per_class)
  assert.equal(partial.models.decision_tree.heldOut?.result?.confusion_matrix, null)
  assert.equal(partial.models.decision_tree.heldOut?.result?.detail_reasons.confusion_matrix?.code, 'HELD_OUT_DETAIL_UNAVAILABLE')
  assert.equal(partial.files[0].availability, 'available')
  assert.equal(partial.files[1].availability, 'unavailable')
  assert.equal(partial.files[1].url, null)

  const identityOnly = deriveBenchmarkView(b7Examples['identity-only'][0].body)
  assert.equal(identityOnly.evidenceStatus, 'current')
  assert.equal(identityOnly.recommendation.available, false)
  assert.equal(identityOnly.recommendation.reason?.code, 'VALIDATION_UNAVAILABLE')
  assert.equal(identityOnly.heldOutComparison.status, 'unavailable')
  assert.equal(identityOnly.heldOutComparison.reason?.code, 'HELD_OUT_UNAVAILABLE')
  assert.equal(identityOnly.experiments.status, 'unavailable')
  assert.equal(identityOnly.datasetPreparation.status, 'unavailable')
  assert.equal(identityOnly.files.length, 0)

  const dashboardSource = readFileSync(new URL('../components/prism/benchmark-dashboard.tsx', import.meta.url), 'utf8')
  assert.doesNotMatch(dashboardSource, /ModelSelectionContext|testing-lab/)
})

test('downloadEvidenceFile enforces indexed relative URLs, preserves bytes/headers, and isolates 404 failures', async (t) => {
  const rejected = await downloadEvidenceFile('https://example.test/evil.csv')
  assert.deepEqual(rejected, {
    ok: false,
    status: 400,
    code: 'EVIDENCE_FILE_UNAVAILABLE',
    message: 'Only indexed local evidence URLs can be downloaded.',
  })

  const attachment = findExample(b7Examples.current, '/api/v1/evidence/files/timings')
  const expectedBytes = Uint8Array.from(Buffer.from(attachment.body_base64, 'base64'))
  const fetchMock = t.mock.method(globalThis, 'fetch', async (url, init) => {
    assert.equal(url, '/api/v1/evidence/files/timings')
    assert.equal(init.cache, 'no-store')
    return new Response(expectedBytes, {
      status: 200,
      headers: attachment.headers,
    })
  })

  const downloaded = await downloadEvidenceFile('/api/v1/evidence/files/timings')
  assert.equal(downloaded.ok, true)
  assert.equal(downloaded.filename, 'fixture_timings.csv')
  assert.equal(downloaded.contentType, 'text/csv')
  assert.equal(downloaded.contentLength, expectedBytes.length)
  assert.deepEqual(downloaded.bytes, expectedBytes)
  assert.equal(fetchMock.mock.callCount(), 1)

  fetchMock.mock.mockImplementation(async () => new Response(expectedBytes, { status: 200 }))
  const noHeaderDownload = await downloadEvidenceFile('/api/v1/evidence/files/timings')
  assert.equal(noHeaderDownload.ok, true)
  assert.equal(noHeaderDownload.contentLength, expectedBytes.length)

  const missing = findExample(b7Examples.partial, '/api/v1/evidence/files/notes')
  fetchMock.mock.mockImplementation(async (url) => {
    assert.equal(url, '/api/v1/evidence/files/notes')
    return Response.json(missing.body, { status: 404 })
  })
  const missingResult = await downloadEvidenceFile('/api/v1/evidence/files/notes')
  assert.deepEqual(missingResult, {
    ok: false,
    status: 404,
    code: 'EVIDENCE_FILE_UNAVAILABLE',
    message: 'The requested evidence file is unavailable.',
  })
})

async function startB7Backend(t, origin, scenario) {
  const dir = await mkdtemp(join(tmpdir(), `prism-b7-${scenario}-`))
  const bundleDir = join(dir, 'bundle_v1')
  const env = {
    ...process.env,
    PRISM_ALLOWED_ORIGIN: origin,
    PRISM_DB_PATH: join(dir, 'prism.sqlite3'),
    PRISM_BUNDLE_DIR: bundleDir,
    PRISM_SAMPLES_DIR: join(dir, 'samples'),
    PRISM_ALLOW_MOCKS: 'false',
  }
  delete env.PRISM_INSTALL_DIR
  const serve = `
import socket
import sys
from dataclasses import replace
from pathlib import Path
import uvicorn
from backend.main import create_app, load_settings
from backend.tests.b7_fixture import install_bundle

install_bundle(Path(${JSON.stringify(bundleDir)}), ${JSON.stringify(scenario)})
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
  let cleaned = false
  const cleanup = async () => {
    if (cleaned) return
    cleaned = true
    if (child.exitCode === null) child.kill()
    await closed
    await rm(dir, { recursive: true, force: true })
  }
  t.after(cleanup)

  const address = await new Promise((resolve, reject) => {
    const lines = createInterface({ input: child.stderr })
    child.once('error', reject)
    let output = ''
    let boundAddress
    const timer = setTimeout(() => reject(new Error(`FastAPI (${scenario}) did not start\n${output}`)), 20_000)
    lines.on('line', (line) => {
      output += `${line}\n`
      const bound = line.match(/^Prism API at (http:\/\/127\.0\.0\.1:\d+)$/)
      if (bound) boundAddress = bound[1]
      if (boundAddress && line.includes('Application startup complete.')) {
        clearTimeout(timer)
        resolve(boundAddress)
      }
    })
    closed.then((code) => {
      clearTimeout(timer)
      reject(new Error(`FastAPI (${scenario}) exited with status ${code}\n${output}`))
    })
  })

  return { address, bundleDir, cleanup }
}

test('dashboard origin exercises all six B7 scenarios and preserves attachment bytes and headers', { timeout: 120_000 }, async (t) => {
  let handler
  const dashboard = createServer((req, res) => handler(req, res))
  dashboard.listen(0, '127.0.0.1')
  await once(dashboard, 'listening')
  t.after(() => new Promise((resolve) => {
    dashboard.closeAllConnections?.()
    dashboard.close(resolve)
  }))
  const { port } = dashboard.address()
  const origin = `http://127.0.0.1:${port}`
  process.env.PRISM_ALLOWED_ORIGIN = origin
  const app = next({ dev: true, webpack: true, hostname: '127.0.0.1', port })
  handler = app.getRequestHandler()
  t.after(() => app.close())
  await app.prepare()

  const page = await fetch(`${origin}/benchmark`)
  assert.equal(page.status, 200)
  const html = await page.text()
  assert.match(html, /Model Benchmark/)
  assert.doesNotMatch(html, /Development mock fixture/)

  for (const scenario of ['current', 'tied', 'historical', 'partial', 'identity-only', 'unavailable']) {
    const backend = await startB7Backend(t, origin, scenario)
    process.env.PRISM_BACKEND_URL = backend.address

    try {
      if (scenario === 'unavailable') {
        await assert.rejects(
          fetchBenchmarkSnapshot(undefined, origin),
          (error) => error instanceof BenchmarkApiError && error.status === 503 && error.code === 'EVIDENCE_UNAVAILABLE',
        )
        const missingFile = await downloadEvidenceFile('/api/v1/evidence/files/timings', undefined, origin)
        assert.deepEqual(missingFile, {
          ok: false,
          status: 404,
          code: 'EVIDENCE_FILE_UNAVAILABLE',
          message: 'The requested evidence file is unavailable.',
        })
        continue
      }

      const snapshot = await fetchBenchmarkSnapshot(undefined, origin)
      assert.deepEqual(snapshot, b7Examples[scenario][0].body)
      const view = deriveBenchmarkView(snapshot)

      if (scenario === 'current') {
        assert.equal(view.recommendation.available, true)
        assert.deepEqual(view.recommendation.recommendedModelIds, ['logistic_regression'])
        assert.equal(view.heldOutComparison.chartComparable, true)

        for (const example of b7Examples.current.slice(2)) {
          const response = await fetch(`${origin}${example.path}`, { cache: 'no-store' })
          assert.equal(response.status, example.status)
          for (const [header, value] of Object.entries(example.headers)) {
            assert.equal(response.headers.get(header), value)
          }
          const bodyBytes = new Uint8Array(await response.arrayBuffer())
          assert.deepEqual(bodyBytes, Uint8Array.from(Buffer.from(example.body_base64, 'base64')))

          const clientDownload = await downloadEvidenceFile(example.path, undefined, origin)
          assert.equal(clientDownload.ok, true)
          assert.deepEqual(clientDownload.bytes, bodyBytes)
        }
      }

      if (scenario === 'tied') {
        assert.equal(view.recommendation.available, true)
        assert.equal(view.recommendation.isTie, true)
        assert.deepEqual(view.recommendation.recommendedModelIds, ['logistic_regression', 'decision_tree'])
      }

      if (scenario === 'historical') {
        assert.equal(view.evidenceStatus, 'historical')
        assert.equal(view.recommendation.available, false)
        assert.equal(view.recommendation.reason?.code, 'BENCHMARK_IDENTITY_MISMATCH')
        assert.equal(view.heldOutComparison.status, 'historical')
        assert.equal(view.heldOutComparison.chartComparable, false)
      }

      if (scenario === 'partial') {
        assert.equal(view.recommendation.available, true)
        assert.equal(view.heldOutComparison.status, 'unavailable')
        assert.equal(view.heldOutComparison.chartComparable, false)
        assert.ok(view.models.decision_tree.heldOut?.result?.per_class)
        assert.equal(view.models.decision_tree.heldOut?.result?.confusion_matrix, null)
        assert.equal(view.files[1].availability, 'unavailable')
        assert.equal(view.files[1].url, null)

        const missing = await downloadEvidenceFile('/api/v1/evidence/files/notes', undefined, origin)
        assert.equal(missing.ok, false)
        assert.equal(missing.status, 404)
        assert.equal(missing.code, 'EVIDENCE_FILE_UNAVAILABLE')

        const available = await downloadEvidenceFile(view.files[0].url, undefined, origin)
        assert.equal(available.ok, true)

        await unlink(join(backend.bundleDir, 'evidence', 'fixture timings.csv'))
        const deleted = await downloadEvidenceFile(view.files[0].url, undefined, origin)
        assert.equal(deleted.ok, false)
        assert.equal(deleted.status, 404)
        assert.equal(deleted.code, 'EVIDENCE_FILE_UNAVAILABLE')

        const rechecked = await fetchBenchmarkSnapshot(undefined, origin)
        assert.equal(rechecked.current_recommendation_available, true)
        assert.equal(rechecked.files[0].availability, 'unavailable')
      }

      if (scenario === 'identity-only') {
        assert.equal(view.evidenceStatus, 'current')
        assert.equal(view.recommendation.available, false)
        assert.equal(view.recommendation.reason?.code, 'VALIDATION_UNAVAILABLE')
        assert.equal(view.heldOutComparison.status, 'unavailable')
        assert.equal(view.experiments.status, 'unavailable')
        assert.equal(view.datasetPreparation.status, 'unavailable')
        assert.equal(view.files.length, 0)
      }
    } finally {
      await backend.cleanup()
    }
  }
})
