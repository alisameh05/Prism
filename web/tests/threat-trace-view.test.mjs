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

const { ThreatAnalysisView, ThreatAlertDetailView } = await import(
  pathToFileURL(fileURLToPath(new URL('../components/prism/threat-analysis.tsx', import.meta.url))).href
)

function makeSummary(overrides = {}) {
  return {
    scope: {
      from_ts: null,
      to_ts: null,
      provider: 'trained',
      run_id: null,
      category: null,
      endpoint: null,
      include_unknown_endpoint: null,
    },
    as_of_commit_seq: 7,
    read_at: '2026-12-02T10:01:00.000Z',
    has_saved_traffic: true,
    alert_filter: { provider: 'trained', as_of_commit_seq: 7 },
    total_alerts: 4,
    distinct_categories: 2,
    unknown_endpoint_count: 1,
    unknown_endpoint_filter: { provider: 'trained', as_of_commit_seq: 7, endpoint: 'unknown' },
    categories: [
      {
        category: 'sql_injection',
        category_label: 'SQL Injection',
        count: 3,
        alert_filter: { provider: 'trained', as_of_commit_seq: 7, category: 'sql_injection' },
      },
      {
        category: 'xss',
        category_label: 'Cross-site scripting',
        count: 1,
        alert_filter: { provider: 'trained', as_of_commit_seq: 7, category: 'xss' },
      },
    ],
    known_endpoints: [
      {
        endpoint: '/search?q=<script>alert(1)</script>',
        endpoint_filter: 'alert-known-1',
        count: 3,
        alert_filter: {
          provider: 'trained',
          as_of_commit_seq: 7,
          endpoint: 'alert-known-1',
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
            provider: 'trained',
            as_of_commit_seq: 7,
            from_ts: '2026-12-02T09:59:00.000Z',
            to_ts: '2026-12-02T10:00:00.000Z',
          },
        },
        {
          from_ts: '2026-12-02T10:00:00.000Z',
          to_ts: '2026-12-02T10:01:00.000Z',
          count: 2,
          alert_filter: {
            provider: 'trained',
            as_of_commit_seq: 7,
            from_ts: '2026-12-02T10:00:00.000Z',
            to_ts: '2026-12-02T10:01:00.000Z',
          },
        },
      ],
    },
    ...overrides,
  }
}

function makeAlertsPage(overrides = {}) {
  return {
    rows: [
      {
        alert_id: 'alert-known-1',
        request_id: 'req-known-1',
        category: 'sql_injection',
        category_label: 'SQL Injection',
        analyzed_at: '2026-12-02T10:00:30.000Z',
        endpoint: '/search?q=<script>alert(1)</script>',
        confidence: 0.94,
        mode: 'manual',
        model_id: 'logistic_regression',
        model_version: 'lr-r1',
        source: 'trained',
        run_id: null,
      },
      {
        alert_id: 'alert-unknown-2',
        request_id: 'req-unknown-2',
        category: 'xss',
        category_label: 'Cross-site scripting',
        analyzed_at: '2026-12-02T09:59:30.000Z',
        endpoint: null,
        confidence: 0.88,
        mode: 'simulation',
        model_id: 'decision_tree',
        model_version: 'dt-r1',
        source: 'trained',
        run_id: 'run-sim-1',
      },
    ],
    matching_count: 4,
    page: 1,
    page_size: 2,
    total_pages: 2,
    scope: { from_ts: null, to_ts: null, provider: 'trained', run_id: null },
    as_of_commit_seq: 7,
    ...overrides,
  }
}

function renderAnalysis(props = {}) {
  return renderToStaticMarkup(
    React.createElement(ThreatAnalysisView, {
      summary: null,
      alerts: null,
      loading: false,
      error: null,
      missingRun: false,
      range: 'all',
      customFrom: '',
      customTo: '',
      rangeError: null,
      provider: 'auto',
      category: 'all',
      endpoint: 'all',
      runId: null,
      activeBinFrom: null,
      categoryOptions: [
        { category: 'sql_injection', label: 'SQL Injection' },
        { category: 'xss', label: 'Cross-site scripting' },
      ],
      endpointOptions: [{ value: 'alert-known-1', label: '/search?q=<script>alert(1)</script>' }],
      filtersActive: false,
      returnScope: '?provider=trained&as_of_commit_seq=7',
      timeZone: 'UTC',
      lastRefreshedAt: '10:01:00',
      onRangeChange: () => {},
      onCustomFromChange: () => {},
      onCustomToChange: () => {},
      onApplyCustomRange: () => {},
      onCategoryChange: () => {},
      onEndpointChange: () => {},
      onProviderChange: () => {},
      onClearFilters: () => {},
      onClearRun: () => {},
      onRefresh: () => {},
      onRetry: () => {},
      onDrillDown: () => {},
      onPageChange: () => {},
      ...props,
    }),
  )
}

test('ThreatAnalysisView renders loading, empty, no-alerts, filtered-empty, error-with-last-known, and loaded states with accessible chart tables', () => {
  const loadingHtml = renderAnalysis({ loading: true })
  assert.match(loadingHtml, /Loading scoped alerts/)
  assert.doesNotMatch(loadingHtml, /Alert read contracts D4/)

  const emptySummary = makeSummary({
    has_saved_traffic: false,
    total_alerts: 0,
    distinct_categories: 0,
    unknown_endpoint_count: 0,
    unknown_endpoint_filter: null,
    categories: [],
    known_endpoints: [],
    timeline: { from_ts: null, to_ts: null, interval_minutes: null, zone: 'UTC', bins: [] },
  })
  const emptyAlerts = makeAlertsPage({ rows: [], matching_count: 0, total_pages: 0 })

  const emptyHtml = renderAnalysis({ summary: emptySummary, alerts: emptyAlerts })
  assert.match(emptyHtml, /No predictions have been saved/)
  assert.match(emptyHtml, /href="\/testing"/)

  const noAlertsHtml = renderAnalysis({ summary: { ...emptySummary, has_saved_traffic: true }, alerts: emptyAlerts })
  assert.match(noAlertsHtml, /No alerts have been saved in this scope/)

  const filteredEmptyHtml = renderAnalysis({ summary: { ...emptySummary, has_saved_traffic: true }, alerts: emptyAlerts, filtersActive: true })
  assert.match(filteredEmptyHtml, /No alerts match these filters/)
  assert.match(filteredEmptyHtml, /Clear filters/)

  const summary = makeSummary()
  const alerts = makeAlertsPage()
  const errorWithLastKnownHtml = renderAnalysis({
    summary,
    alerts,
    error: 'Local service unavailable.',
  })
  assert.match(errorWithLastKnownHtml, /Alert records could not be loaded/)
  assert.match(errorWithLastKnownHtml, /last known/i)
  assert.match(errorWithLastKnownHtml, /Retry/)

  const loadedHtml = renderAnalysis({ summary, alerts })
  // No mock fixture disclaimers on trained data
  assert.doesNotMatch(loadedHtml, /Mock fixtures/)
  assert.doesNotMatch(loadedHtml, /Development mock data/)

  // Accessible chart data tables for timeline, categories, and endpoints
  assert.match(loadedHtml, /View timeline data table/)
  assert.match(loadedHtml, /View category data table/)
  assert.match(loadedHtml, /View endpoint data table/)
  assert.match(loadedHtml, /1-minute UTC bins/)

  // Endpoint plain-text escaping & unknown endpoint presentation
  assert.match(loadedHtml, /\/search\?q=&lt;script&gt;alert\(1\)&lt;\/script&gt;/)
  assert.doesNotMatch(loadedHtml, /<script>alert\(1\)<\/script>/)
  assert.match(loadedHtml, /Endpoint unknown/)

  // View alert link preserves returnScope
  assert.match(loadedHtml, /href="\/threats\/alerts\/alert-known-1\?provider=trained&amp;as_of_commit_seq=7"/)
  assert.match(loadedHtml, /Page 1 of 2 · 4 results/)

  // Clustered timeline point exposes constituent alert links when selected
  const binSelectedHtml = renderAnalysis({
    summary,
    alerts,
    activeBinFrom: summary.timeline.bins[0].from_ts,
  })
  assert.match(binSelectedHtml, /Alerts in selected time bin/)
  assert.match(binSelectedHtml, /View alert alert-known-1/)
})

test('ThreatAlertDetailView distinguishes unavailable related request from missing alert and preserves return links', () => {
  const alertSummary = {
    alert_id: 'alert-sim-1',
    request_id: 'req-sim-1',
    category: 'sql_injection',
    category_label: 'SQL Injection',
    analyzed_at: '2026-12-02T09:59:30.000Z',
    endpoint: null,
    confidence: 0.731,
    mode: 'simulation',
    model_id: 'logistic_regression',
    model_version: 'lr-r1',
    source: 'trained',
    run_id: 'run-sim-1',
  }

  const missingHtml = renderToStaticMarkup(
    React.createElement(ThreatAlertDetailView, {
      alertId: 'missing-alert',
      returnScope: '?provider=trained&as_of_commit_seq=7&page=2',
      status: 'missing',
      detail: null,
      errorMessage: '',
      onRetry: () => {},
    }),
  )
  assert.match(missingHtml, /Alert not found/)
  assert.match(missingHtml, /href="\/threats\?provider=trained&amp;as_of_commit_seq=7&amp;page=2"/)

  const invalidHtml = renderToStaticMarkup(
    React.createElement(ThreatAlertDetailView, {
      alertId: 'bad/id',
      returnScope: '?provider=trained&as_of_commit_seq=7',
      status: 'invalid',
      detail: null,
      errorMessage: '',
      onRetry: () => {},
    }),
  )
  assert.match(invalidHtml, /Invalid alert ID/)
  assert.doesNotMatch(invalidHtml, /Alert not found/)

  const unavailableRelatedHtml = renderToStaticMarkup(
    React.createElement(ThreatAlertDetailView, {
      alertId: 'alert-sim-1',
      returnScope: '?provider=trained&as_of_commit_seq=7',
      status: 'ready',
      detail: { summary: alertSummary, request: null, request_availability: 'unavailable' },
      errorMessage: '',
      onRetry: () => {},
    }),
  )
  assert.doesNotMatch(unavailableRelatedHtml, /Alert not found/)
  assert.match(unavailableRelatedHtml, /Related request evidence unavailable/)
  assert.match(unavailableRelatedHtml, /SQL Injection/)
  assert.match(unavailableRelatedHtml, /req-sim-1/)
  assert.match(unavailableRelatedHtml, /lr-r1/)

  const availableHtml = renderToStaticMarkup(
    React.createElement(ThreatAlertDetailView, {
      alertId: 'alert-sim-1',
      returnScope: '?provider=trained&as_of_commit_seq=7',
      status: 'ready',
      detail: {
        summary: alertSummary,
        request: {
          request_id: 'req-sim-1',
          analyzed_at: '2026-12-02T09:59:30.000Z',
          method: 'UNKNOWN',
          endpoint: null,
          mode: 'simulation',
          model_id: 'logistic_regression',
          model_name: 'Logistic Regression',
          model_version: 'lr-r1',
          source: 'trained',
          verdict: 'malicious',
          class_id: 'sql_injection',
          class_label: 'SQL Injection',
          confidence: 0.731,
          inference_time_ms: 1.25,
          run_id: 'run-sim-1',
        },
        request_availability: 'available',
      },
      errorMessage: '',
      onRetry: () => {},
    }),
  )
  assert.match(availableHtml, /View exact stored request/)
  assert.match(availableHtml, /href="\/traffic\/requests\/req-sim-1\?fromAlert=alert-sim-1&amp;returnScope=provider%3Dtrained%26as_of_commit_seq%3D7"/)
})
