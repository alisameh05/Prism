'use client'

import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from 'react'
import Link from 'next/link'
import { Activity, AlertCircle, ArrowDown, ArrowUp, ChevronLeft, ChevronRight, ExternalLink, Search, X } from 'lucide-react'
import { EmptyState, ErrorState, LoadingState, StatusIndicator, UnavailableState } from '@/components/prism/status-indicator'
import {
  formatTrafficFullTimestamp, formatTrafficTimestamp, modeLabels, TrafficVerdictBadge,
} from '@/components/prism/traffic-shared'
import { modelFamilies, type ModelId } from '@/lib/prism/model-discovery'
import {
  defaultHistoryPageSize, hasActiveHistoryFilters, historyRowOutcome, isOpaqueId,
  queryRequestHistory, readHistoryCategories, RequestHistoryError, validateSearchQuery,
  type HistoryCategoryOption, type HistoryMode, type HistoryProvider, type HistoryProviderFilter,
  type HistoryQueryFilters, type HistorySortBy, type HistorySortOrder, type HistoryVerdict,
  type RequestHistoryPage, type SavedRequestSummary,
} from '@/lib/prism/request-history'

export type HistoryRangePreset = 'all' | '24h' | '7d' | '30d' | 'custom'

export type InitialHistoryScope = {
  range?: HistoryRangePreset
  fromTs?: string | null
  toTs?: string | null
  mode?: 'all' | HistoryMode
  modelId?: 'all' | ModelId
  verdict?: 'all' | HistoryVerdict
  category?: string
  provider?: HistoryProviderFilter
  sortBy?: HistorySortBy
  sortOrder?: HistorySortOrder
  page?: number
  asOfCommitSeq?: number | null
}

const providerLabels: Record<HistoryProvider, string> = {
  trained: 'Trained',
  mock: 'Development mock',
  all: 'All sources',
}
const rangeHours: Record<'24h' | '7d' | '30d', number> = { '24h': 24, '7d': 24 * 7, '30d': 24 * 30 }

function toLocalDatetimeInput(iso: string | null | undefined) {
  if (!iso) return ''
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''
  const pad = (value: number) => String(value).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`
}

function fromLocalDatetimeInput(value: string): string | null {
  if (!value.trim()) return null
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? null : date.toISOString()
}

function resolveRangeBounds(
  range: HistoryRangePreset,
  customFrom: string,
  customTo: string,
  exactFrom: string | null,
  exactTo: string | null,
): { fromTs: string | null; toTs: string | null; error: string | null } {
  if (range === 'all') return { fromTs: null, toTs: null, error: null }
  if (range === 'custom') {
    const fromTs = exactFrom ?? (customFrom ? fromLocalDatetimeInput(customFrom) : null)
    const toTs = exactTo ?? (customTo ? fromLocalDatetimeInput(customTo) : null)
    if ((customFrom && !fromTs) || (customTo && !toTs)) {
      return { fromTs: null, toTs: null, error: 'Enter valid start and end dates.' }
    }
    if (fromTs && toTs && Date.parse(fromTs) >= Date.parse(toTs)) {
      return { fromTs: null, toTs: null, error: 'Start time must be earlier than end time.' }
    }
    return { fromTs: fromTs ?? null, toTs: toTs ?? null, error: null }
  }
  return {
    fromTs: new Date(Date.now() - rangeHours[range] * 3_600_000).toISOString(),
    toTs: null,
    error: null,
  }
}

function buildTrafficReturnParams(
  filters: HistoryQueryFilters,
  range: HistoryRangePreset,
  pagination: { page: number; asOfCommitSeq?: number | null; pinnedProvider?: HistoryProvider | null },
): URLSearchParams {
  // Persist only structured scope/paging fields; submitted search text stays out of URLs.
  const params = new URLSearchParams()
  if (filters.runId && isOpaqueId(filters.runId)) {
    params.set('run_id', filters.runId)
    params.set('view', 'history')
  }
  if (filters.mode !== 'all') params.set('mode', filters.mode)
  if (filters.modelId !== 'all') params.set('model_id', filters.modelId)
  if (filters.verdict !== 'all') params.set('verdict', filters.verdict)
  if (filters.category !== 'all') params.set('category', filters.category)
  if (filters.provider !== 'auto') params.set('provider', filters.provider)
  else if (pagination.asOfCommitSeq != null && pagination.pinnedProvider) params.set('provider', pagination.pinnedProvider)
  if (range === '24h' || range === '7d' || range === '30d') params.set('range', range)
  else if (range === 'custom') {
    if (filters.fromTs) params.set('from_ts', filters.fromTs)
    if (filters.toTs) params.set('to_ts', filters.toTs)
  }
  if (filters.sortBy !== 'timestamp') params.set('sort_by', filters.sortBy)
  if (filters.sortOrder !== 'desc') params.set('sort_order', filters.sortOrder)
  if (pagination.page > 1) params.set('page', String(pagination.page))
  if (pagination.asOfCommitSeq != null) params.set('as_of_commit_seq', String(pagination.asOfCommitSeq))
  return params
}

function RequestHistoryTable({ rows, returnQuery }: { rows: SavedRequestSummary[]; returnQuery: string }) {
  return <div className="traffic-table-scroll" tabIndex={0} aria-label="Scrollable request records">
    <table className="traffic-table">
      <caption className="sr-only">Saved request predictions and provenance</caption>
      <thead>
        <tr>
          <th scope="col">Time</th>
          <th scope="col">Request</th>
          <th scope="col">Verdict</th>
          <th scope="col">Confidence</th>
          <th scope="col">Mode · model</th>
          <th scope="col">Inference duration</th>
          <th scope="col"><span className="sr-only">Open detail</span></th>
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => {
          const method = row.method === 'UNKNOWN' ? 'Unknown' : row.method
          const endpoint = row.endpoint || 'Unknown endpoint'
          const detailQuery = returnQuery ? `?${new URLSearchParams({ returnScope: returnQuery })}` : ''
          const detailHref = `/traffic/requests/${encodeURIComponent(row.request_id)}${detailQuery}`
          const fullTime = formatTrafficFullTimestamp(row.analyzed_at)
          const categoryText = row.verdict === 'malicious' ? (row.class_label ?? row.class_id) : null
          return <tr key={row.request_id}>
            <td className="traffic-time-cell">
              <time dateTime={row.analyzed_at} title={fullTime} aria-label={fullTime}>{formatTrafficTimestamp(row.analyzed_at)}</time>
              <span>{row.request_id}</span>
            </td>
            <td>
              <div className="traffic-request-link">
                <span className={`traffic-method method-${row.method.toLowerCase()}`}>{method}</span>
                <span className="traffic-endpoint">
                  <strong title={endpoint}>{endpoint}</strong>
                  {row.run_id && <small>Run {row.run_id}</small>}
                </span>
              </div>
            </td>
            <td>
              <TrafficVerdictBadge verdict={row.verdict} />
              {categoryText && <small className="traffic-category">{categoryText}</small>}
            </td>
            <td className="traffic-numeric">{(row.confidence * 100).toFixed(1)}%</td>
            <td>
              <span className="traffic-model-cell">
                {modeLabels[row.mode]}
                <small>
                  {row.model_name} · {row.model_version}
                  {row.source === 'mock' && <> · <span className="traffic-provenance-tag">Mock</span></>}
                </small>
              </span>
            </td>
            <td className="traffic-numeric">{row.inference_time_ms.toFixed(3)} ms</td>
            <td>
              <Link
                className="traffic-text-button traffic-view-request"
                href={detailHref}
                aria-label={`View request ${row.request_id}, ${method} ${endpoint}`}
              >
                View request<ExternalLink aria-hidden="true" />
              </Link>
            </td>
          </tr>
        })}
      </tbody>
    </table>
  </div>
}

export function RequestHistoryPanel({
  runId,
  initialScope,
  scoped,
  onRunModeDetected,
}: {
  runId?: string
  initialScope?: InitialHistoryScope
  scoped?: boolean
  onRunModeDetected?: (mode: HistoryMode) => void
}) {
  const initialRange: HistoryRangePreset = initialScope?.range
    ?? (initialScope?.fromTs || initialScope?.toTs ? 'custom' : 'all')

  const [searchDraft, setSearchDraft] = useState('')
  const [searchError, setSearchError] = useState<string | null>(null)
  const [mode, setMode] = useState<'all' | HistoryMode>(initialScope?.mode ?? 'all')
  const [modelId, setModelId] = useState<'all' | ModelId>(initialScope?.modelId ?? 'all')
  const [verdict, setVerdict] = useState<'all' | HistoryVerdict>(initialScope?.verdict ?? 'all')
  const [category, setCategory] = useState<string>(initialScope?.category ?? 'all')
  const [provider, setProvider] = useState<HistoryProviderFilter>(initialScope?.provider ?? 'auto')
  const [range, setRange] = useState<HistoryRangePreset>(initialRange)
  const [customFrom, setCustomFrom] = useState(() => toLocalDatetimeInput(initialScope?.fromTs))
  const [customTo, setCustomTo] = useState(() => toLocalDatetimeInput(initialScope?.toTs))
  const [exactBounds, setExactBounds] = useState<{ fromTs: string | null; toTs: string | null }>({
    fromTs: initialScope?.fromTs ?? null,
    toTs: initialScope?.toTs ?? null,
  })
  const [rangeError, setRangeError] = useState<string | null>(null)
  const [sortBy, setSortBy] = useState<HistorySortBy>(initialScope?.sortBy ?? 'timestamp')
  const [sortOrder, setSortOrder] = useState<HistorySortOrder>(initialScope?.sortOrder ?? 'desc')

  const [categories, setCategories] = useState<HistoryCategoryOption[]>([])
  const [records, setRecords] = useState<RequestHistoryPage | null>(null)
  const [appliedSnapshot, setAppliedSnapshot] = useState<{
    filters: HistoryQueryFilters
    range: HistoryRangePreset
    returnQuery: string
  } | null>(null)
  const [lastRefreshedAt, setLastRefreshedAt] = useState<string>('')
  const [loading, setLoading] = useState(true)
  const [missingRun, setMissingRun] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const searchDraftRef = useRef('')
  const activeFiltersRef = useRef<HistoryQueryFilters | null>(null)
  const activeRangeRef = useRef<HistoryRangePreset>(initialRange)
  const activePageRef = useRef<{ page: number; asOfCommitSeq: number | null; pinnedProvider: HistoryProvider | null }>({
    page: initialScope?.page ?? 1,
    asOfCommitSeq: initialScope?.asOfCommitSeq ?? null,
    pinnedProvider: initialScope?.provider && initialScope.provider !== 'auto' ? initialScope.provider : null,
  })
  const requestController = useRef<AbortController | null>(null)
  const categoryController = useRef<AbortController | null>(null)
  const searchTimer = useRef<ReturnType<typeof setTimeout> | null>(null)

  const timeZone = useMemo(() => Intl.DateTimeFormat().resolvedOptions().timeZone || 'Local time', [])

  const mergeCategories = useCallback((incoming: HistoryCategoryOption[]) => {
    if (!incoming.length) return
    setCategories((previous) => {
      const merged = new Map(previous.map((item) => [item.category, item]))
      for (const item of incoming) merged.set(item.category, item)
      return Array.from(merged.values()).sort((a, b) => a.label.localeCompare(b.label) || a.category.localeCompare(b.category))
    })
  }, [])

  const executeQuery = useCallback(async (
    filters: HistoryQueryFilters,
    rangePreset: HistoryRangePreset,
    pagination: { page: number; asOfCommitSeq?: number | null; pinnedProvider?: HistoryProvider | null },
  ) => {
    requestController.current?.abort()
    const controller = new AbortController()
    requestController.current = controller
    activeFiltersRef.current = filters
    activeRangeRef.current = rangePreset
    activePageRef.current = {
      page: pagination.page,
      asOfCommitSeq: pagination.asOfCommitSeq ?? null,
      pinnedProvider: pagination.pinnedProvider ?? null,
    }
    setLoading(true)
    setError(null)
    setMissingRun(false)
    try {
      const result = await queryRequestHistory(filters, pagination, controller.signal)
      if (controller.signal.aborted) return
      const nextParams = buildTrafficReturnParams(filters, rangePreset, {
        page: result.page,
        asOfCommitSeq: result.as_of_commit_seq,
        pinnedProvider: result.scope.provider,
      })
      const returnQuery = nextParams.toString()
      if (typeof window !== 'undefined') {
        window.history.replaceState(window.history.state, '', `${window.location.pathname}${returnQuery ? `?${returnQuery}` : ''}`)
      }
      setRecords(result)
      setAppliedSnapshot({ filters, range: rangePreset, returnQuery })
      setLastRefreshedAt(new Date().toLocaleTimeString())
      if (runId && result.rows[0]?.mode) onRunModeDetected?.(result.rows[0].mode)
      const rowCategories = result.rows
        .filter((row) => row.verdict === 'malicious')
        .map((row) => ({ category: row.class_id, label: row.class_label ?? row.class_id }))
      mergeCategories(rowCategories)
    } catch (failure) {
      if (controller.signal.aborted) return
      if (failure instanceof RequestHistoryError && failure.status === 404) {
        setMissingRun(true)
        setRecords(null)
      } else {
        setError(failure instanceof Error ? failure.message : 'Request history could not be loaded. Try again.')
      }
    } finally {
      if (!controller.signal.aborted) setLoading(false)
    }
  }, [mergeCategories, onRunModeDetected, runId])

  const loadFresh = useCallback((overrides?: Partial<{
    search: string
    mode: 'all' | HistoryMode
    modelId: 'all' | ModelId
    verdict: 'all' | HistoryVerdict
    category: string
    provider: HistoryProviderFilter
    range: HistoryRangePreset
    customFrom: string
    customTo: string
    exactFrom: string | null
    exactTo: string | null
    sortBy: HistorySortBy
    sortOrder: HistorySortOrder
    page: number
    asOfCommitSeq: number | null
  }>) => {
    if (searchTimer.current) {
      clearTimeout(searchTimer.current)
      searchTimer.current = null
    }
    const nextSearch = overrides?.search ?? searchDraftRef.current
    const searchCheck = validateSearchQuery(nextSearch)
    if (searchCheck) {
      setSearchError(searchCheck)
      setLoading(false)
      return
    }
    setSearchError(null)

    const nextRange = overrides?.range ?? range
    const nextFrom = overrides?.customFrom ?? customFrom
    const nextTo = overrides?.customTo ?? customTo
    const nextExactFrom = overrides && 'exactFrom' in overrides ? (overrides.exactFrom ?? null) : exactBounds.fromTs
    const nextExactTo = overrides && 'exactTo' in overrides ? (overrides.exactTo ?? null) : exactBounds.toTs
    const bounds = resolveRangeBounds(nextRange, nextFrom, nextTo, nextExactFrom, nextExactTo)
    if (bounds.error) {
      setRangeError(bounds.error)
      setLoading(false)
      return
    }
    setRangeError(null)

    const nextProvider = overrides?.provider ?? provider
    const filters: HistoryQueryFilters = {
      search: nextSearch,
      mode: overrides?.mode ?? mode,
      modelId: overrides?.modelId ?? modelId,
      verdict: overrides?.verdict ?? verdict,
      category: overrides?.category ?? category,
      provider: nextProvider,
      runId: runId ?? null,
      fromTs: bounds.fromTs,
      toTs: bounds.toTs,
      sortBy: overrides?.sortBy ?? sortBy,
      sortOrder: overrides?.sortOrder ?? sortOrder,
      pageSize: defaultHistoryPageSize,
    }
    const cutoff = overrides?.asOfCommitSeq ?? null
    const targetPage = cutoff !== null ? (overrides?.page ?? 1) : 1
    const pinnedProvider = cutoff !== null && nextProvider !== 'auto' ? nextProvider : null
    void executeQuery(filters, nextRange, { page: targetPage, asOfCommitSeq: cutoff, pinnedProvider })
  }, [
    category, customFrom, customTo, exactBounds.fromTs, exactBounds.toTs,
    executeQuery, mode, modelId, provider, range, runId, sortBy, sortOrder, verdict,
  ])

  useEffect(() => {
    categoryController.current?.abort()
    const controller = new AbortController()
    categoryController.current = controller
    void readHistoryCategories(provider, runId ?? null, controller.signal).then((items) => {
      if (!controller.signal.aborted) mergeCategories(items)
    })
    return () => controller.abort()
  }, [mergeCategories, provider, runId])

  useEffect(() => {
    loadFresh({
      page: initialScope?.page ?? 1,
      asOfCommitSeq: initialScope?.asOfCommitSeq ?? null,
      exactFrom: initialScope?.fromTs ?? null,
      exactTo: initialScope?.toTs ?? null,
    })
    return () => {
      requestController.current?.abort()
      if (searchTimer.current) clearTimeout(searchTimer.current)
    }
    // Initial load runs on mount or run scope change; interactive changes dispatch directly.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [runId])

  function handleSearchChange(nextValue: string) {
    searchDraftRef.current = nextValue
    setSearchDraft(nextValue)
    const validation = validateSearchQuery(nextValue)
    setSearchError(validation)
    if (searchTimer.current) {
      clearTimeout(searchTimer.current)
      searchTimer.current = null
    }
    if (validation) return
    if (!nextValue.trim() && appliedSnapshot?.filters.search.trim()) {
      loadFresh({ search: '' })
      return
    }
    searchTimer.current = setTimeout(() => {
      loadFresh({ search: nextValue })
    }, 300)
  }

  function handleSearchSubmit(event: FormEvent) {
    event.preventDefault()
    loadFresh({ search: searchDraftRef.current })
  }

  function clearAllFilters() {
    searchDraftRef.current = ''
    setSearchDraft('')
    setSearchError(null)
    setMode('all')
    setModelId('all')
    setVerdict('all')
    setCategory('all')
    setProvider('auto')
    setRange('all')
    setCustomFrom('')
    setCustomTo('')
    setExactBounds({ fromTs: null, toTs: null })
    setRangeError(null)
    loadFresh({
      search: '',
      mode: 'all',
      modelId: 'all',
      verdict: 'all',
      category: 'all',
      provider: 'auto',
      range: 'all',
      customFrom: '',
      customTo: '',
      exactFrom: null,
      exactTo: null,
    })
  }

  function changeSort(nextSort: HistorySortBy) {
    const nextOrder: HistorySortOrder = sortBy === nextSort
      ? (sortOrder === 'desc' ? 'asc' : 'desc')
      : 'desc'
    setSortBy(nextSort)
    setSortOrder(nextOrder)
    loadFresh({ sortBy: nextSort, sortOrder: nextOrder })
  }

  function goToPage(targetPage: number) {
    if (loading || !records || !activeFiltersRef.current) return
    void executeQuery(activeFiltersRef.current, activeRangeRef.current, {
      page: targetPage,
      asOfCommitSeq: records.as_of_commit_seq,
      pinnedProvider: records.scope.provider,
    })
  }

  function retryLastQuery() {
    if (loading) return
    if (activeFiltersRef.current) {
      void executeQuery(activeFiltersRef.current, activeRangeRef.current, activePageRef.current)
    } else {
      loadFresh()
    }
  }

  const appliedFilters = appliedSnapshot?.filters ?? activeFiltersRef.current
  const filtersActive = appliedFilters ? hasActiveHistoryFilters(appliedFilters) : false
  const outcome = records ? historyRowOutcome(records, filtersActive) : null

  const categoryOptions = useMemo(() => {
    const options = new Map(categories.map((item) => [item.category, item.label]))
    if (category !== 'all' && !options.has(category)) {
      options.set(category, category)
    }
    return Array.from(options.entries())
      .map(([value, label]) => ({ value, label }))
      .sort((a, b) => a.label.localeCompare(b.label) || a.value.localeCompare(b.value))
  }, [categories, category])

  const appliedChips = useMemo(() => {
    if (!appliedFilters) return []
    const chips: string[] = []
    if (appliedFilters.runId) chips.push(`Run: ${appliedFilters.runId}`)
    if (appliedFilters.search.trim()) chips.push('Search active')
    if (appliedFilters.mode !== 'all') chips.push(`Mode: ${modeLabels[appliedFilters.mode]}`)
    if (appliedFilters.modelId !== 'all') {
      const label = modelFamilies.find((family) => family.id === appliedFilters.modelId)?.label ?? appliedFilters.modelId
      chips.push(`Model: ${label}`)
    }
    if (appliedFilters.verdict !== 'all') {
      chips.push(`Verdict: ${appliedFilters.verdict === 'normal' ? 'Legitimate' : 'Malicious'}`)
    }
    if (appliedFilters.category !== 'all') {
      const label = categoryOptions.find((item) => item.value === appliedFilters.category)?.label ?? appliedFilters.category
      chips.push(`Category: ${label}`)
    }
    if (appliedFilters.provider !== 'auto') chips.push(`Source: ${providerLabels[appliedFilters.provider]}`)
    const appliedRange = appliedSnapshot?.range ?? 'all'
    if (appliedRange !== 'all' && (appliedFilters.fromTs || appliedFilters.toTs)) {
      const rangeLabel = appliedRange === '24h'
        ? 'Last 24 hours'
        : appliedRange === '7d'
          ? 'Last 7 days'
          : appliedRange === '30d'
            ? 'Last 30 days'
            : 'Custom date range'
      chips.push(`Time: ${rangeLabel}`)
    }
    return chips
  }, [appliedFilters, appliedSnapshot?.range, categoryOptions])

  const sortButton = (key: HistorySortBy, label: string) => {
    const active = sortBy === key
    const direction = active ? (sortOrder === 'asc' ? 'ascending' : 'descending') : 'not sorted'
    return <button
      className="traffic-sort-button"
      type="button"
      aria-label={`Sort by ${label}, ${direction}`}
      aria-pressed={active}
      onClick={() => changeSort(key)}
    >
      {label}
      {active && (sortOrder === 'asc' ? <ArrowUp aria-hidden="true" /> : <ArrowDown aria-hidden="true" />)}
    </button>
  }

  return <section
    id="traffic-panel-history"
    role={scoped ? undefined : 'tabpanel'}
    aria-labelledby={scoped ? undefined : 'traffic-tab-history'}
    aria-busy={loading}
    className="traffic-panel"
  >
    <div className="traffic-panel-heading history-heading">
      <div>
        <h2>Request history</h2>
        <p>Search saved request text or parsed endpoint. Submitted search text stays out of URLs and diagnostics.</p>
      </div>
      <div className="traffic-stream-actions">
        {records?.scope.provider === 'mock' && <StatusIndicator status="warning" label="Development mock scope" compact />}
        <button
          className="traffic-refresh-button"
          type="button"
          aria-disabled={loading}
          onClick={() => { if (!loading) loadFresh() }}
        >
          <Activity aria-hidden="true" />Refresh history
        </button>
      </div>
    </div>

    <div className="traffic-filter-bar">
      <form className="traffic-search-form" onSubmit={handleSearchSubmit} role="search" aria-label="Search request history">
        <label className="traffic-search">
          <Search aria-hidden="true" />
          <span className="sr-only">Search request text or endpoint</span>
          <input
            type="search"
            value={searchDraft}
            onChange={(event) => handleSearchChange(event.target.value)}
            placeholder="Search request text or endpoint"
            aria-invalid={Boolean(searchError)}
            aria-describedby={searchError ? 'history-search-error' : undefined}
          />
        </label>
        <button className="traffic-refresh-button traffic-search-submit" type="submit" aria-disabled={Boolean(searchError)}>
          Search
        </button>
      </form>
      {searchError && <p id="history-search-error" className="traffic-inline-error" role="alert"><AlertCircle aria-hidden="true" />{searchError}</p>}

      <div className="traffic-filter-selects">
        <label>
          <span className="sr-only">Filter by mode</span>
          <select value={mode} onChange={(event) => {
            const value = event.target.value as 'all' | HistoryMode
            setMode(value)
            loadFresh({ mode: value })
          }}>
            <option value="all">All modes</option>
            <option value="manual">Manual</option>
            <option value="simulation">Simulation</option>
            <option value="bulk">Bulk</option>
          </select>
        </label>
        <label>
          <span className="sr-only">Filter by model</span>
          <select value={modelId} onChange={(event) => {
            const value = event.target.value as 'all' | ModelId
            setModelId(value)
            loadFresh({ modelId: value })
          }}>
            <option value="all">All models</option>
            {modelFamilies.map((family) => <option key={family.id} value={family.id}>{family.label}</option>)}
          </select>
        </label>
        <label>
          <span className="sr-only">Filter by verdict</span>
          <select value={verdict} onChange={(event) => {
            const value = event.target.value as 'all' | HistoryVerdict
            setVerdict(value)
            loadFresh({ verdict: value })
          }}>
            <option value="all">All verdicts</option>
            <option value="normal">Legitimate</option>
            <option value="malicious">Malicious</option>
          </select>
        </label>
        <label>
          <span className="sr-only">Filter by attack category</span>
          <select value={category} onChange={(event) => {
            const value = event.target.value
            setCategory(value)
            loadFresh({ category: value })
          }}>
            <option value="all">All categories</option>
            {categoryOptions.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}
          </select>
        </label>
        <label>
          <span className="sr-only">Filter by model source</span>
          <select value={provider} onChange={(event) => {
            const value = event.target.value as HistoryProviderFilter
            setProvider(value)
            loadFresh({ provider: value })
          }}>
            <option value="auto">Default source</option>
            <option value="trained">Trained</option>
            <option value="mock">Development mock</option>
            <option value="all">All sources</option>
          </select>
        </label>
        <label>
          <span className="sr-only">Filter by date range</span>
          <select value={range} onChange={(event) => {
            const value = event.target.value as HistoryRangePreset
            setRange(value)
            setExactBounds({ fromTs: null, toTs: null })
            setRangeError(null)
            if (value !== 'custom') loadFresh({ range: value, exactFrom: null, exactTo: null })
          }}>
            <option value="all">Any time</option>
            <option value="24h">Last 24 hours</option>
            <option value="7d">Last 7 days</option>
            <option value="30d">Last 30 days</option>
            <option value="custom">Custom range</option>
          </select>
        </label>
      </div>

      {range === 'custom' && <div className="traffic-custom-range">
        <label>
          <span>From ({timeZone})</span>
          <input
            type="datetime-local"
            step="1"
            value={customFrom}
            aria-invalid={Boolean(rangeError)}
            aria-describedby={rangeError ? 'history-range-error' : undefined}
            onChange={(event) => {
              setCustomFrom(event.target.value)
              setExactBounds((prev) => ({ ...prev, fromTs: null }))
              setRangeError(null)
            }}
          />
        </label>
        <label>
          <span>To ({timeZone})</span>
          <input
            type="datetime-local"
            step="1"
            value={customTo}
            aria-invalid={Boolean(rangeError)}
            aria-describedby={rangeError ? 'history-range-error' : undefined}
            onChange={(event) => {
              setCustomTo(event.target.value)
              setExactBounds((prev) => ({ ...prev, toTs: null }))
              setRangeError(null)
            }}
          />
        </label>
        <button type="button" className="traffic-refresh-button" onClick={() => loadFresh({ range: 'custom' })}>
          Apply range
        </button>
      </div>}
      {rangeError && <p id="history-range-error" className="traffic-inline-error" role="alert"><AlertCircle aria-hidden="true" />{rangeError}</p>}

      {(appliedChips.length > 0 || filtersActive) && <div className="traffic-active-filters">
        <div className="traffic-filter-chips" aria-label="Active filters">
          {appliedChips.map((chip) => <span className="traffic-filter-chip" key={chip}>{chip}</span>)}
        </div>
        {filtersActive && <button className="traffic-text-button" type="button" onClick={clearAllFilters}>
          <X aria-hidden="true" />Clear filters
        </button>}
      </div>}
    </div>

    <div className="traffic-sort-toolbar">
      <span>
        {records
          ? `${records.matching_count} matching ${records.matching_count === 1 ? 'request' : 'requests'} · Source: ${providerLabels[records.scope.provider]} · Snapshot #${records.as_of_commit_seq}`
          : loading ? 'Reading request history…' : 'Request history'}
        {lastRefreshedAt && ` · Updated ${lastRefreshedAt}`}
      </span>
      <div>
        Sort by {sortButton('timestamp', 'Time')}
        {sortButton('confidence', 'Confidence')}
        {sortButton('inference_time_ms', 'Inference time')}
      </div>
    </div>

    {loading && !records && <div className="traffic-state">
      <LoadingState label="Loading request records" detail="Reading saved prediction history…" skeletonRows={5} />
    </div>}

    {missingRun && <div className="traffic-state">
      <UnavailableState
        title={mode === 'bulk' ? 'Batch not found' : 'Run not found'}
        detail={mode === 'bulk' ? 'This bulk batch could not be found.' : 'No saved run matches this run ID.'}
        action={<Link className="traffic-text-button" href="/traffic">Go to Request History</Link>}
      />
    </div>}

    {error && <div className="traffic-state">
      <ErrorState
        title="Request records could not be loaded"
        detail={records ? `${error} Last confirmed update at ${lastRefreshedAt}.` : error}
        action={<button className="traffic-text-button" type="button" onClick={retryLastQuery}>Retry</button>}
      />
    </div>}

    {!missingRun && records && outcome === 'empty' && !error && <div className="traffic-state">
      <EmptyState
        title={runId ? (mode === 'bulk' ? 'No saved requests for this batch' : 'No saved requests for this run') : 'No requests analyzed yet'}
        detail={runId ? 'Predictions committed for this run will appear here.' : 'Run a manual request, simulation, or bulk batch in Testing Lab to inspect saved predictions.'}
        action={runId
          ? <Link className="traffic-text-button" href="/traffic">Browse all request history</Link>
          : <Link className="traffic-text-button" href="/testing">Open Testing Lab</Link>}
      />
    </div>}

    {!missingRun && records && outcome === 'filtered-empty' && !error && <div className="traffic-state">
      <EmptyState
        title="No requests match these filters"
        detail="Try a broader search or clear one or more filters."
        action={<button className="traffic-text-button" type="button" onClick={clearAllFilters}>Clear filters</button>}
      />
    </div>}

    {!missingRun && records && records.rows.length > 0 && (
      <RequestHistoryTable rows={records.rows} returnQuery={appliedSnapshot?.returnQuery ?? ''} />
    )}

    {!missingRun && records && <div className="traffic-pagination">
      <span>
        {records.total_pages > 0
          ? `Page ${records.page} of ${records.total_pages} · ${records.matching_count} ${records.matching_count === 1 ? 'result' : 'results'}`
          : `${records.matching_count} results`}
      </span>
      <div>
        <button
          className="traffic-page-button"
          type="button"
          aria-label="Previous page"
          disabled={records.page <= 1}
          aria-disabled={loading || records.page <= 1}
          onClick={() => goToPage(records.page - 1)}
        >
          <ChevronLeft aria-hidden="true" />Previous
        </button>
        <button
          className="traffic-page-button"
          type="button"
          aria-label="Next page"
          disabled={records.page >= records.total_pages}
          aria-disabled={loading || records.page >= records.total_pages}
          onClick={() => goToPage(records.page + 1)}
        >
          Next<ChevronRight aria-hidden="true" />
        </button>
      </div>
    </div>}
  </section>
}
