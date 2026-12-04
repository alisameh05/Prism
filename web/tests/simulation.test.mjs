import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  controlSimulation, defaultSimulationRate, findSimulationStart, isSimulationRate,
  readSamplePack, readSimulation, startSimulation,
} from '../lib/prism/simulation.ts'

const run = {
  run_id: 'run_saved', mode: 'simulation', state: 'interrupted', model_id: 'decision_tree',
  model_version: 'tree-1', source: 'trained', effective_requests_per_second: 2,
  sample_count: 10, saved_count: 3, failed_count: 1, inference_failed_count: 0, storage_failed_count: 1,
  progress_incomplete: false, failure_reason: null,
}

test('simulation scheduling accepts the inclusive bounds and fractional rates', () => {
  assert.equal(defaultSimulationRate, 2)
  assert.deepEqual([0.49, 0.5, 1.25, 10, 10.01, Infinity, NaN].map(isSimulationRate),
    [false, true, true, true, false, false, false])
})

test('lost Start recovery reads the originally bound run and leaves its interrupted progress intact', async (t) => {
  const start = {
    operation_key: 'original_start', model_id: 'decision_tree', expected_model_version: 'tree-1',
    expected_source: 'trained', requests_per_second: 2,
  }
  t.mock.method(globalThis, 'fetch', async (url, init) => {
    if (init.method === 'POST') {
      assert.equal(url, '/api/v1/runs/simulation')
      assert.deepEqual(JSON.parse(init.body), start)
      throw new TypeError('Response dropped after admission')
    }
    assert.equal(url, '/api/v1/operations/original_start')
    assert.equal(init.method, undefined)
    return Response.json({ kind: 'simulation_start', state: 'committed', result: run })
  })
  await assert.rejects(startSimulation(start), /Response dropped/)
  assert.deepEqual(await findSimulationStart(start.operation_key), run)
})

test('an original key is eligible for resend only after authoritative absence', async (t) => {
  const fetch = t.mock.method(globalThis, 'fetch', async () => Response.json({ error: { code: 'RECORD_NOT_FOUND' } }, { status: 404 }))
  assert.equal(await findSimulationStart('original_start'), null)
  fetch.mock.mockImplementation(async () => Response.json({ error: { code: 'STORAGE_FAILED' } }, { status: 500 }))
  await assert.rejects(findSimulationStart('original_start'), { status: 500, code: 'STORAGE_FAILED' })
  fetch.mock.mockImplementation(async () => Response.json({ kind: 'simulation_start', state: 'committed', result: {} }))
  await assert.rejects(findSimulationStart('original_start'), /Invalid simulation snapshot/)
})

test('run-ID recovery returns server-confirmed state and effective rate after a lost control reply', async (t) => {
  const control = { action: 'set_speed', requests_per_second: 0.5 }
  t.mock.method(globalThis, 'fetch', async (url, init) => {
    assert.equal(url, '/api/v1/runs/simulation/run_saved')
    if (init.method === 'PATCH') {
      assert.deepEqual(JSON.parse(init.body), control)
      throw new TypeError('Response dropped after control')
    }
    assert.equal(init.method, undefined)
    return Response.json({ ...run, state: 'paused', effective_requests_per_second: 0.5 })
  })
  await assert.rejects(controlSimulation('run_saved', control), /Response dropped/)
  const confirmed = await readSimulation('run_saved')
  assert.equal(confirmed.state, 'paused')
  assert.equal(confirmed.effective_requests_per_second, 0.5)
})

test('sample recheck reports the server reason and sees a restored held-out pack', async (t) => {
  const fetch = t.mock.method(globalThis, 'fetch', async (url) => {
    assert.equal(url, '/api/v1/readiness')
    return Response.json({ sample_pack: { status: 'unavailable', reason: { message: 'The held-out split does not match.' } } })
  })
  assert.equal(await readSamplePack(), 'The held-out split does not match.')
  fetch.mock.mockImplementation(async () => Response.json({ sample_pack: { status: 'ready', reason: null } }))
  assert.equal(await readSamplePack(), null)
})
