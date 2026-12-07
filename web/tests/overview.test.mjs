import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  OverviewApiError,
  buildAlertDetailHref,
  buildOverviewQuery,
  buildOverviewRangeBounds,
  buildThreatsHref,
  buildTrafficHref,
  deriveOverviewViewState,
  fetchOverviewSnapshot,
} from '../lib/prism/overview-service.ts'

function validOverviewResponse() {
  return {
    scope: { from_ts: null, to_ts: null, provider: 'trained', run_id: null },
    as_of_commit_seq: 0,
    read_at: '2026-12-07T18:00:00.000Z',
    activity: {
      status: 'available',
      reason: null,
      data: {
        has_saved_traffic: false,
        history_filter: { provider: 'trained', as_of_commit_seq: 0 },
        total_predictions: 0,
        normal_predictions: 0,
        malicious_predictions: 0,
        malicious_share: null,
        mean_inference_time_ms: null,
        mean_inference_sample_count: 0,
        categories: [],
        timeline: { from_ts: null, to_ts: null, interval_minutes: null, zone: 'UTC', bins: [] },
      },
    },
    recent_alerts: {
      status: 'available',
      reason: null,
      data: { alert_filter: { provider: 'trained', as_of_commit_seq: 0 }, rows: [] },
    },
    readiness: {
      status: 'available',
      reason: null,
      data: {
        service: { status: 'ready', reason: null },
        storage: { status: 'ready', reason: null },
        sample_pack: { status: 'ready', reason: null },
        models: [
          { model_id: 'logistic_regression', status: 'ready', model_version: 'lr-1', source: 'trained', reason: null },
          { model_id: 'decision_tree', status: 'ready', model_version: 'dt-1', source: 'trained', reason: null },
          { model_id: 'ann', status: 'unavailable', model_version: null, source: null, reason: { code: 'MODEL_MISSING', message: 'ANN artifact missing.' } },
        ],
        benchmark_evidence: { status: 'ready', reason: null },
        active_simulation: null,
      },
    },
    benchmark: {
      status: 'unavailable',
      reason: { code: 'MODEL_NOT_SELECTED', message: 'Select a model to view its benchmark.' },
      selected_model_id: null,
      model: null,
      evidence_readiness: { status: 'ready', reason: null },
      data: null,
    },
  }
}

test('buildOverviewQuery and buildOverviewRangeBounds encode scope parameters without empty keys', () => {
  const now = new Date('2026-12-07T18:00:00.000Z')
  assert.deepEqual(buildOverviewRangeBounds('all', now), {})
  assert.deepEqual(buildOverviewRangeBounds('24h', now), {
    from_ts: '2026-12-06T18:00:00.000Z',
    to_ts: '2026-12-07T18:00:00.000Z',
  })

  assert.equal(buildOverviewQuery({}), '')
  assert.equal(
    buildOverviewQuery({
      from_ts: '2026-12-06T18:00:00.000Z',
      to_ts: '2026-12-07T18:00:00.000Z',
      provider: 'mock',
      selected_model_id: 'decision_tree',
    }),
    '?from_ts=2026-12-06T18%3A00%3A00.000Z&to_ts=2026-12-07T18%3A00%3A00.000Z&provider=mock&selected_model_id=decision_tree',
  )
})

test('fetchOverviewSnapshot validates live responses and surfaces unreachable or invalid errors safely', async (t) => {
  const payload = validOverviewResponse()
  const fetchMock = t.mock.method(globalThis, 'fetch', async (url, init) => {
    assert.equal(url, '/api/v1/overview?selected_model_id=logistic_regression')
    assert.equal(init.cache, 'no-store')
    return Response.json(payload)
  })
  const snapshot = await fetchOverviewSnapshot({ selected_model_id: 'logistic_regression' })
  assert.equal(snapshot.read_at, payload.read_at)
  assert.equal(snapshot.readiness.status, 'available')
  assert.equal(fetchMock.mock.callCount(), 1)

  fetchMock.mock.mockImplementation(async () =>
    Response.json({ error: { code: 'BACKEND_UNREACHABLE', message: 'Start or restart the local Prism API, then try again.' } }, { status: 502 }),
  )
  await assert.rejects(
    fetchOverviewSnapshot({}),
    (error) => error instanceof OverviewApiError && error.code === 'BACKEND_UNREACHABLE' && error.status === 502,
  )

  fetchMock.mock.mockImplementation(async () => Response.json({ scope: null }))
  await assert.rejects(fetchOverviewSnapshot({}), /Invalid overview response/)

  const invalidSeq = validOverviewResponse()
  invalidSeq.as_of_commit_seq = 'not-an-int'
  fetchMock.mock.mockImplementation(async () => Response.json(invalidSeq))
  await assert.rejects(fetchOverviewSnapshot({}), /Invalid overview response/)
})

test('drill-down link builders preserve full API scope and exact alert IDs', () => {
  const historyFilter = {
    provider: 'trained',
    as_of_commit_seq: 12,
    from_ts: '2026-12-06T00:00:00.000Z',
    to_ts: '2026-12-07T00:00:00.000Z',
    run_id: 'run_42',
  }
  assert.equal(
    buildTrafficHref(historyFilter),
    '/traffic?view=history&provider=trained&as_of_commit_seq=12&from_ts=2026-12-06T00%3A00%3A00.000Z&to_ts=2026-12-07T00%3A00%3A00.000Z&run_id=run_42',
  )

  const categoryFilter = {
    provider: 'all',
    as_of_commit_seq: 9,
    category: 'sql_injection',
  }
  assert.equal(
    buildThreatsHref(categoryFilter),
    '/threats?provider=all&as_of_commit_seq=9&category=sql_injection',
  )

  assert.equal(buildAlertDetailHref('alert/with spaces'), '/threats/alerts/alert%2Fwith%20spaces')
})

test('deriveOverviewViewState classifies empty, filtered-empty, loaded, partial-failure and matching held-out states', () => {
  const empty = validOverviewResponse()
  const emptyView = deriveOverviewViewState(empty)
  assert.equal(emptyView.activityState, 'empty')
  assert.equal(emptyView.alertsState, 'empty')
  assert.equal(emptyView.recentAlerts.length, 0)
  assert.equal(emptyView.heldOutSummary, null)
  assert.equal(emptyView.readiness.service.state, 'ready')
  assert.equal(emptyView.readiness.storage.state, 'ready')
  assert.equal(emptyView.readiness.sampleTraffic.state, 'ready')

  const filteredEmpty = validOverviewResponse()
  filteredEmpty.activity.data.has_saved_traffic = true
  assert.equal(deriveOverviewViewState(filteredEmpty).activityState, 'filtered-empty')

  const loaded = validOverviewResponse()
  loaded.activity.data = {
    ...loaded.activity.data,
    has_saved_traffic: true,
    total_predictions: 8,
    normal_predictions: 2,
    malicious_predictions: 6,
    malicious_share: 0.75,
    mean_inference_time_ms: 4.5,
    mean_inference_sample_count: 8,
  }
  loaded.recent_alerts.data.rows = Array.from({ length: 6 }, (_, index) => ({
    alert_id: `alert-${index + 1}`,
    request_id: `req-${index + 1}`,
    category: 'sql_injection',
    category_label: 'SQL Injection',
    analyzed_at: '2026-12-07T17:59:00.000Z',
    endpoint: index === 0 ? null : '/login',
    confidence: 0.92,
    mode: 'manual',
    model_id: 'logistic_regression',
    model_version: 'lr-1',
    source: 'trained',
    run_id: null,
  }))
  loaded.benchmark = {
    status: 'available',
    reason: null,
    selected_model_id: 'logistic_regression',
    model: { model_id: 'logistic_regression', status: 'ready', model_version: 'lr-1', source: 'trained', reason: null },
    evidence_readiness: { status: 'unavailable', reason: { code: 'EVIDENCE_UNAVAILABLE', message: 'Other model stale.' } },
    data: {
      dataset_revision: 'ds-v1',
      split_id: 'test-v1',
      sample_count: 100,
      model_version: 'lr-1',
      protocol: { id: 'p-1', class_ids: ['normal', 'sql_injection'], averaging: { macro_f1: 'macro' }, undefined_class: 'zero' },
      metrics: {
        accuracy: 0.95, precision: 0.94, recall: 0.93, f1: 0.935, macro_f1: 0.92, weighted_f1: 0.94,
        attack_false_positive_rate: 0.02, attack_false_negative_rate: 0.05,
      },
      metric_reasons: {},
    },
  }
  const loadedView = deriveOverviewViewState(loaded)
  assert.equal(loadedView.activityState, 'loaded')
  assert.equal(loadedView.alertsState, 'loaded')
  assert.equal(loadedView.recentAlerts.length, 5)
  assert.equal(loadedView.heldOutSummary?.model_version, 'lr-1')

  // Mismatched revision must suppress held-out summary even if status claims available
  const mismatched = structuredClone(loaded)
  mismatched.benchmark.data.model_version = 'lr-stale'
  assert.equal(deriveOverviewViewState(mismatched).heldOutSummary, null)

  // Partial failure: alerts unavailable while activity, readiness, and benchmark remain available
  const partial = structuredClone(loaded)
  partial.recent_alerts = {
    status: 'unavailable',
    reason: { code: 'STORAGE_FAILED', message: 'Recent alerts could not be loaded.' },
    data: null,
  }
  const partialView = deriveOverviewViewState(partial)
  assert.equal(partialView.activityState, 'loaded')
  assert.equal(partialView.alertsState, 'unavailable')
  assert.equal(partialView.heldOutSummary?.model_version, 'lr-1')
})
