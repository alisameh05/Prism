import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { registerHooks } from 'node:module'
import { test } from 'node:test'
import { fileURLToPath, pathToFileURL } from 'node:url'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import ts from 'typescript'

const webRoot = new URL('../', import.meta.url)

registerHooks({
  resolve(specifier, context, nextResolve) {
    if (specifier.startsWith('@/')) {
      const target = new URL(specifier.slice(2), webRoot)
      for (const ext of ['', '.tsx', '.ts', '.js', '.mjs']) {
        const candidate = ext ? new URL(`${target.href}${ext}`) : target
        try {
          readFileSync(candidate)
          return { shortCircuit: true, url: candidate.href }
        } catch {
          // continue checking candidate extensions
        }
      }
    }
    if (specifier === 'next/link') {
      return { shortCircuit: true, url: new URL('next-link-stub', webRoot).href }
    }
    if (specifier === 'next/navigation') {
      return { shortCircuit: true, url: new URL('next-navigation-stub', webRoot).href }
    }
    return nextResolve(specifier, context)
  },
  load(url, context, nextLoad) {
    if (url.endsWith('/next-link-stub')) {
      return {
        shortCircuit: true,
        format: 'module',
        source: `import React from 'react'; export default function Link({ href, children, ...props }) { return React.createElement('a', { href: typeof href === 'string' ? href : String(href), ...props }, children); }`,
      }
    }
    if (url.endsWith('/next-navigation-stub')) {
      return {
        shortCircuit: true,
        format: 'module',
        source: `export function useRouter() { return { push() {} }; } export function usePathname() { return '/'; } export function useSearchParams() { return new URLSearchParams(); }`,
      }
    }
    if (url.endsWith('.tsx')) {
      const source = readFileSync(fileURLToPath(url), 'utf8')
      const { outputText } = ts.transpileModule(source, {
        fileName: fileURLToPath(url),
        compilerOptions: {
          module: ts.ModuleKind.ESNext,
          target: ts.ScriptTarget.ES2022,
          jsx: ts.JsxEmit.ReactJSX,
          esModuleInterop: true,
        },
      })
      return { shortCircuit: true, format: 'module', source: outputText }
    }
    return nextLoad(url, context)
  },
})

const { OverviewView } = await import(pathToFileURL(fileURLToPath(new URL('../components/prism/overview-dashboard.tsx', import.meta.url))).href)

function makeSnapshot(overrides = {}) {
  return {
    scope: { from_ts: null, to_ts: null, provider: 'trained', run_id: null },
    as_of_commit_seq: 10,
    read_at: '2026-12-07T18:00:00.000Z',
    activity: {
      status: 'available',
      reason: null,
      data: {
        has_saved_traffic: false,
        history_filter: { provider: 'trained', as_of_commit_seq: 10 },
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
      data: { alert_filter: { provider: 'trained', as_of_commit_seq: 10 }, rows: [] },
    },
    readiness: {
      status: 'available',
      reason: null,
      data: {
        service: { status: 'ready', reason: null },
        storage: { status: 'ready', reason: null },
        sample_pack: { status: 'ready', reason: null },
        models: [
          { model_id: 'logistic_regression', status: 'ready', model_version: 'lr-r1', source: 'trained', reason: null },
          { model_id: 'decision_tree', status: 'ready', model_version: 'dt-r2', source: 'trained', reason: null },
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
    ...overrides,
  }
}

function renderView(props) {
  return renderToStaticMarkup(
    React.createElement(OverviewView, {
      snapshot: null,
      loading: false,
      error: null,
      range: 'all',
      provider: 'auto',
      activeModelId: 'decision_tree',
      timeZone: 'UTC',
      onRangeChange: () => {},
      onProviderChange: () => {},
      onRefresh: () => {},
      onClearRange: () => {},
      onResetProvider: () => {},
      onNavigate: () => {},
      ...props,
    }),
  )
}

test('OverviewView renders cold loading, empty, filtered-empty, loaded, partial-failure and unavailable states without mock fixture copy', () => {
  // 1. Cold loading
  const loadingHtml = renderView({ loading: true })
  assert.match(loadingHtml, /Overview/)
  assert.match(loadingHtml, /Checking/i)
  assert.doesNotMatch(loadingHtml, /fixture-backed/i)

  // 2. Empty store (even with a non-all range selected)
  const emptyHtml = renderView({ snapshot: makeSnapshot() })
  assert.match(emptyHtml, /No requests analyzed yet/)
  assert.match(emptyHtml, /href="\/testing"/)
  assert.match(emptyHtml, /No alerts in this range/)
  assert.match(emptyHtml, /N\/A/)
  assert.match(emptyHtml, /Check models in Testing Lab/)
  assert.doesNotMatch(emptyHtml, /Demo fixtures are for interface development only/)

  const emptyRangedHtml = renderView({ snapshot: makeSnapshot(), range: '24h' })
  assert.match(emptyRangedHtml, /No requests analyzed yet/)
  assert.match(emptyRangedHtml, /Clear date range/)

  // 3. Filtered-empty (by range vs by model source)
  const filtered = makeSnapshot()
  filtered.activity.data.has_saved_traffic = true
  const filteredHtml = renderView({ snapshot: filtered, range: '24h' })
  assert.match(filteredHtml, /No requests in this range/)
  assert.match(filteredHtml, /Clear date range/)

  const sourceFilteredHtml = renderView({ snapshot: filtered, range: 'all', provider: 'trained' })
  assert.match(sourceFilteredHtml, /No predictions for this model source/)
  assert.match(sourceFilteredHtml, /Use default source/)
  assert.doesNotMatch(sourceFilteredHtml, /Clear date range/)

  // 4. Loaded with 6 alerts (capped at 5), matching benchmark, active simulation, scoped drill-downs
  const loaded = makeSnapshot()
  loaded.activity.data = {
    has_saved_traffic: true,
    history_filter: { provider: 'trained', as_of_commit_seq: 10 },
    total_predictions: 8,
    normal_predictions: 2,
    malicious_predictions: 6,
    malicious_share: 0.75,
    mean_inference_time_ms: 3.4,
    mean_inference_sample_count: 8,
    categories: [
      {
        category: 'sql_injection',
        category_label: 'SQL Injection',
        count: 6,
        alert_filter: { provider: 'trained', as_of_commit_seq: 10, category: 'sql_injection' },
      },
    ],
    timeline: {
      from_ts: '2026-12-07T17:00:00.000Z',
      to_ts: '2026-12-07T18:00:00.000Z',
      interval_minutes: 60,
      zone: 'UTC',
      bins: [
        {
          from_ts: '2026-12-07T17:00:00.000Z',
          to_ts: '2026-12-07T18:00:00.000Z',
          count: 8,
          history_filter: { provider: 'trained', as_of_commit_seq: 10, from_ts: '2026-12-07T17:00:00.000Z', to_ts: '2026-12-07T18:00:00.000Z' },
        },
      ],
    },
  }
  loaded.recent_alerts.data.rows = Array.from({ length: 6 }, (_, idx) => ({
    alert_id: `alert-${idx + 1}`,
    request_id: `req-${idx + 1}`,
    category: 'sql_injection',
    category_label: 'SQL Injection',
    analyzed_at: '2026-12-07T17:30:00.000Z',
    endpoint: idx === 0 ? null : '/search',
    confidence: 0.91,
    mode: 'manual',
    model_id: 'decision_tree',
    model_version: 'dt-r2',
    source: 'trained',
    run_id: null,
  }))
  loaded.readiness.data.active_simulation = {
    run_id: 'sim-1',
    mode: 'simulation',
    model_id: 'decision_tree',
    model_version: 'dt-r2',
    source: 'trained',
    state: 'running',
    effective_requests_per_second: 2,
    sample_count: 10,
    saved_count: 4,
    failed_count: 0,
    inference_failed_count: 0,
    storage_failed_count: 0,
    progress_incomplete: false,
    failure_reason: null,
  }
  loaded.benchmark = {
    status: 'available',
    reason: null,
    selected_model_id: 'decision_tree',
    model: { model_id: 'decision_tree', status: 'ready', model_version: 'dt-r2', source: 'trained', reason: null },
    evidence_readiness: { status: 'ready', reason: null },
    data: {
      dataset_revision: 'ds-2026',
      split_id: 'split-test-frozen',
      sample_count: 150,
      model_version: 'dt-r2',
      protocol: { id: 'prism-v1', class_ids: ['normal', 'sql_injection'], averaging: { macro_f1: 'macro' }, undefined_class: 'zero' },
      metrics: {
        accuracy: 0.92, precision: 0.91, recall: 0.9, f1: 0.905,
        macro_f1: 0.885, weighted_f1: 0.915, attack_false_positive_rate: 0.03, attack_false_negative_rate: 0.07,
      },
      metric_reasons: {},
    },
  }

  const loadedHtml = renderView({ snapshot: loaded })
  assert.match(loadedHtml, /75\.0%/)
  assert.match(loadedHtml, /Denominator: 8 predictions/)
  assert.match(loadedHtml, /n = 8 recorded predictions/)
  assert.match(loadedHtml, /href="\/threats\/alerts\/alert-1"/)
  assert.match(loadedHtml, /href="\/threats\/alerts\/alert-5"/)
  assert.doesNotMatch(loadedHtml, /href="\/threats\/alerts\/alert-6"/)
  assert.match(loadedHtml, /Endpoint unknown/)
  assert.match(loadedHtml, /href="\/traffic\?view=history&amp;provider=trained&amp;as_of_commit_seq=10"/)
  assert.match(loadedHtml, /href="\/threats\?provider=trained&amp;as_of_commit_seq=10&amp;category=sql_injection"/)
  assert.match(loadedHtml, /href="\/testing\?mode=simulation"/)
  assert.match(loadedHtml, /0\.885/)
  assert.match(loadedHtml, /92\.0%/)
  assert.match(loadedHtml, /split-test-frozen/)
  assert.match(loadedHtml, /dt-r2/)

  // 5. Partial failure: alerts fail, activity and benchmark still render
  const partial = makeSnapshot({
    activity: loaded.activity,
    benchmark: loaded.benchmark,
    recent_alerts: {
      status: 'unavailable',
      reason: { code: 'STORAGE_FAILED', message: 'Recent alerts could not be loaded.' },
      data: null,
    },
  })
  const partialHtml = renderView({ snapshot: partial })
  assert.match(partialHtml, /Recent alerts could not be loaded/)
  assert.match(partialHtml, /75\.0%/)
  assert.match(partialHtml, /0\.885/)

  // 6. Service unreachable error
  const errorHtml = renderView({ error: 'Cannot reach the local Prism API. Start or restart it, then retry.' })
  assert.match(errorHtml, /Local service unavailable/)
  assert.match(errorHtml, /Retry/)
})

test('OverviewView isolates service, storage, sample traffic, readiness, benchmark and mock provenance independently', () => {
  const partialReadiness = makeSnapshot()
  partialReadiness.readiness.data.storage = {
    status: 'unavailable',
    reason: { code: 'STORAGE_UNAVAILABLE', message: 'History database locked.' },
  }
  partialReadiness.readiness.data.sample_pack = {
    status: 'unavailable',
    reason: { code: 'SAMPLE_PACK_UNAVAILABLE', message: 'Held-out sample pack missing.' },
  }
  partialReadiness.readiness.data.benchmark_evidence = {
    status: 'unavailable',
    reason: { code: 'EVIDENCE_UNAVAILABLE', message: 'Benchmark manifest mismatch.' },
  }
  const partialReadinessHtml = renderView({ snapshot: partialReadiness })
  assert.match(partialReadinessHtml, /History database locked\./)
  assert.match(partialReadinessHtml, /Held-out sample pack missing\./)
  assert.match(partialReadinessHtml, /Benchmark manifest mismatch\./)
  assert.match(partialReadinessHtml, /Local API connected/)

  const readinessDown = makeSnapshot({
    readiness: {
      status: 'unavailable',
      reason: { code: 'READINESS_UNAVAILABLE', message: 'Component readiness could not be loaded.' },
      data: null,
    },
  })
  const readinessDownHtml = renderView({ snapshot: readinessDown })
  assert.match(readinessDownHtml, /System readiness could not be read/)
  assert.match(readinessDownHtml, /Retry readiness/)
  assert.match(readinessDownHtml, /No requests analyzed yet/)

  const mockScope = makeSnapshot({
    scope: { from_ts: null, to_ts: null, provider: 'mock', run_id: null },
  })
  mockScope.activity.data.history_filter = { provider: 'mock', as_of_commit_seq: 10 }
  mockScope.activity.data.has_saved_traffic = true
  mockScope.activity.data.total_predictions = 1
  mockScope.activity.data.normal_predictions = 1
  const mockHtml = renderView({ snapshot: mockScope, provider: 'mock' })
  assert.match(mockHtml, /Mock predictions/)
  assert.match(mockHtml, /MOCK/)
})
