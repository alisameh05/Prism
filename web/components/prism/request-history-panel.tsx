'use client'

import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from 'react'
import Link from 'next/link'
import { AlertCircle, ListFilter, RefreshCw, Search, X } from 'lucide-react'
import { NumberTicker } from '@/components/magicui/number-ticker'
import { EmptyState, ErrorState, LoadingState, StatusIndicator, UnavailableState } from '@/components/prism/status-indicator'
import { modeLabels, TrafficTable, type TrafficRow } from '@/components/prism/traffic-shared'
import { Button } from '@/components/ui/button'
import { Pagination, PaginationContent, PaginationItem, PaginationNext, PaginationPrevious } from '@/components/ui/pagination'
import { Popover, PopoverDescription, PopoverPopup, PopoverTitle, PopoverTrigger } from '@/components/ui/popover'
import { Select, SelectItem, SelectPopup, SelectTrigger, SelectValue } from '@/components/ui/select'
import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group'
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

  type FilterKey = 'search' | 'mode' | 'model' | 'verdict' | 'category' | 'provider' | 'time'
  const appliedChips = useMemo(() => {
    if (!appliedFilters) return []
    const chips: { key: FilterKey | 'run'; label: string }[] = []
    if (appliedFilters.runId) chips.push({ key: 'run', label: `Run: ${appliedFilters.runId}` })
    if (appliedFilters.search.trim()) chips.push({ key: 'search', label: 'Search active' })
    if (appliedFilters.mode !== 'all') chips.push({ key: 'mode', label: `Mode: ${modeLabels[appliedFilters.mode]}` })
    if (appliedFilters.modelId !== 'all') {
      const label = modelFamilies.find((family) => family.id === appliedFilters.modelId)?.label ?? appliedFilters.modelId
      chips.push({ key: 'model', label: `Model: ${label}` })
    }
    if (appliedFilters.verdict !== 'all') {
      chips.push({ key: 'verdict', label: `Verdict: ${appliedFilters.verdict === 'normal' ? 'Legitimate' : 'Malicious'}` })
    }
    if (appliedFilters.category !== 'all') {
      const label = categoryOptions.find((item) => item.value === appliedFilters.category)?.label ?? appliedFilters.category
      chips.push({ key: 'category', label: `Category: ${label}` })
    }
    if (appliedFilters.provider !== 'auto') chips.push({ key: 'provider', label: `Source: ${providerLabels[appliedFilters.provider]}` })
    const appliedRange = appliedSnapshot?.range ?? 'all'
    if (appliedRange !== 'all' && (appliedFilters.fromTs || appliedFilters.toTs)) {
      const rangeLabel = appliedRange === '24h'
        ? 'Last 24 hours'
        : appliedRange === '7d'
          ? 'Last 7 days'
          : appliedRange === '30d'
            ? 'Last 30 days'
            : 'Custom date range'
      chips.push({ key: 'time', label: `Time: ${rangeLabel}` })
    }
    return chips
  }, [appliedFilters, appliedSnapshot?.range, categoryOptions])

  // Filters behind the Filters button (search and run scope are shown elsewhere).
  const panelFilterCount = appliedChips.filter((chip) => chip.key !== 'run' && chip.key !== 'search').length

  function removeFilter(key: FilterKey) {
    if (key === 'search') {
      searchDraftRef.current = ''
      setSearchDraft('')
      setSearchError(null)
      loadFresh({ search: '' })
    } else if (key === 'mode') {
      setMode('all')
      loadFresh({ mode: 'all' })
    } else if (key === 'model') {
      setModelId('all')
      loadFresh({ modelId: 'all' })
    } else if (key === 'verdict') {
      setVerdict('all')
      loadFresh({ verdict: 'all' })
    } else if (key === 'category') {
      setCategory('all')
      loadFresh({ category: 'all' })
    } else if (key === 'provider') {
      setProvider('auto')
      loadFresh({ provider: 'auto' })
    } else {
      setRange('all')
      setCustomFrom('')
      setCustomTo('')
      setExactBounds({ fromTs: null, toTs: null })
      setRangeError(null)
      loadFresh({ range: 'all', customFrom: '', customTo: '', exactFrom: null, exactTo: null })
    }
  }

  const tableRows = useMemo<TrafficRow[]>(() => {
    const returnQuery = appliedSnapshot?.returnQuery ?? ''
    const detailQuery = returnQuery ? `?${new URLSearchParams({ returnScope: returnQuery })}` : ''
    return (records?.rows ?? []).map((row) => ({
      id: row.request_id,
      href: `/traffic/requests/${encodeURIComponent(row.request_id)}${detailQuery}`,
      timestamp: row.analyzed_at,
      method: row.method,
      endpoint: row.endpoint ?? '',
      verdict: row.verdict,
      category: row.verdict === 'malicious' ? (row.class_label ?? row.class_id) : null,
      confidence: row.confidence,
      inferenceMs: row.inference_time_ms,
      mode: row.mode,
      modelId: row.model_id,
      modelName: row.model_name,
      modelVersion: row.model_version,
      source: row.source,
    }))
  }, [appliedSnapshot?.returnQuery, records?.rows])

  const modeItems = [
    { value: 'all', label: 'All modes' },
    { value: 'manual', label: 'Manual' },
    { value: 'simulation', label: 'Simulation' },
    { value: 'bulk', label: 'Bulk' },
  ]
  const modelItems = [{ value: 'all', label: 'All models' }, ...modelFamilies.map((family) => ({ value: family.id, label: family.label }))]
  const categoryItems = [{ value: 'all', label: 'All categories' }, ...categoryOptions]
  const providerItems = [
    { value: 'auto', label: 'Default source' },
    { value: 'trained', label: 'Trained' },
    { value: 'mock', label: 'Development mock' },
    { value: 'all', label: 'All sources' },
  ]
  const rangeItems = [
    { value: 'all', label: 'Any time' },
    { value: '24h', label: 'Last 24 hours' },
    { value: '7d', label: 'Last 7 days' },
    { value: '30d', label: 'Last 30 days' },
    { value: 'custom', label: 'Custom range' },
  ]

  function filterSelect(id: string, label: string, value: string, items: { value: string; label: string }[], onChange: (next: string) => void) {
    return <div className="tr-filter-field">
      <span id={id} className="tr-filter-label">{label}</span>
      <Select value={value} items={items} onValueChange={(next) => { if (next) onChange(String(next)) }}>
        <SelectTrigger aria-labelledby={id} className="tr-filter-trigger"><SelectValue /></SelectTrigger>
        <SelectPopup align="start">
          {items.map((item) => <SelectItem key={item.value} value={item.value}>{item.label}</SelectItem>)}
        </SelectPopup>
      </Select>
    </div>
  }

  return <section
    id="traffic-panel-history"
    role={scoped ? undefined : 'tabpanel'}
    aria-labelledby={scoped ? undefined : 'traffic-tab-history'}
    aria-busy={loading}
    className="tr-panel"
  >
    <div className="tr-panel-head">
      <div className="tr-panel-title">
        <h2>Request history</h2>
        <p>Search saved request text or endpoint. Search text stays out of URLs and logs.</p>
      </div>
      <div className="tr-panel-actions">
        {records?.scope.provider === 'mock' && <StatusIndicator status="warning" label="Development mock scope" compact />}
        <Button
          variant="outline"
          size="sm"
          aria-disabled={loading || undefined}
          className={loading ? 'is-busy' : undefined}
          onClick={() => { if (!loading) loadFresh() }}
        >
          <RefreshCw aria-hidden="true" className="tr-refresh-icon" />Refresh history
        </Button>
      </div>
    </div>

    <div className="tr-toolbar">
      <form className="tr-search-form" onSubmit={handleSearchSubmit} role="search" aria-label="Search request history">
        <label className="tr-search">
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
        <Button variant="secondary" type="submit" aria-disabled={Boolean(searchError) || undefined}>Search</Button>
      </form>

      <Popover>
        <PopoverTrigger render={<Button variant="secondary" className="tr-filters-trigger" />}>
          <ListFilter aria-hidden="true" />Filters
          {panelFilterCount > 0 && <span className="tr-filters-count" aria-label={`${panelFilterCount} applied`}>{panelFilterCount}</span>}
        </PopoverTrigger>
        <PopoverPopup className="tr-filters-popup" align="end">
          <div className="tr-filters-head">
            <PopoverTitle>Filters</PopoverTitle>
            <PopoverDescription>Each change applies at once and returns to page 1.</PopoverDescription>
          </div>
          <div className="tr-filter-field">
            <span id="history-filter-verdict" className="tr-filter-label">Verdict</span>
            <ToggleGroup
              aria-labelledby="history-filter-verdict"
              value={[verdict]}
              onValueChange={(next) => {
                const value = (next[0] ?? 'all') as 'all' | HistoryVerdict
                setVerdict(value)
                loadFresh({ verdict: value })
              }}
            >
              <ToggleGroupItem value="all">All</ToggleGroupItem>
              <ToggleGroupItem value="normal">Legitimate</ToggleGroupItem>
              <ToggleGroupItem value="malicious">Malicious</ToggleGroupItem>
            </ToggleGroup>
          </div>
          {filterSelect('history-filter-mode', 'Mode', mode, modeItems, (value) => {
            setMode(value as 'all' | HistoryMode)
            loadFresh({ mode: value as 'all' | HistoryMode })
          })}
          {filterSelect('history-filter-model', 'Model', modelId, modelItems, (value) => {
            setModelId(value as 'all' | ModelId)
            loadFresh({ modelId: value as 'all' | ModelId })
          })}
          {filterSelect('history-filter-category', 'Attack category', category, categoryItems, (value) => {
            setCategory(value)
            loadFresh({ category: value })
          })}
          {filterSelect('history-filter-source', 'Model source', provider, providerItems, (value) => {
            setProvider(value as HistoryProviderFilter)
            loadFresh({ provider: value as HistoryProviderFilter })
          })}
          {filterSelect('history-filter-range', 'Time', range, rangeItems, (value) => {
            const next = value as HistoryRangePreset
            setRange(next)
            setExactBounds({ fromTs: null, toTs: null })
            setRangeError(null)
            if (next !== 'custom') loadFresh({ range: next, exactFrom: null, exactTo: null })
          })}
          {range === 'custom' && <div className="tr-custom-range">
            <label>
              <span className="tr-filter-label">From ({timeZone})</span>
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
              <span className="tr-filter-label">To ({timeZone})</span>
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
            <Button variant="secondary" size="sm" onClick={() => loadFresh({ range: 'custom' })}>Apply range</Button>
            {rangeError && <p id="history-range-error" className="tr-inline-error" role="alert"><AlertCircle aria-hidden="true" />{rangeError}</p>}
          </div>}
          {filtersActive && <div className="tr-filters-foot">
            <Button variant="ghost" size="sm" onClick={clearAllFilters}><X aria-hidden="true" />Clear filters</Button>
          </div>}
        </PopoverPopup>
      </Popover>
    </div>
    {searchError && <p id="history-search-error" className="tr-inline-error" role="alert"><AlertCircle aria-hidden="true" />{searchError}</p>}
    {range !== 'custom' && rangeError && <p className="tr-inline-error" role="alert"><AlertCircle aria-hidden="true" />{rangeError}</p>}

    {(appliedChips.length > 0 || filtersActive) && <div className="tr-chips-row">
      <ul className="tr-chips" aria-label="Active filters">
        {appliedChips.map((chip) => <li key={chip.key} className="tr-chip">
          <span>{chip.label}</span>
          {chip.key !== 'run' && <button type="button" className="tr-chip-remove" aria-label={`Remove filter ${chip.label}`} onClick={() => removeFilter(chip.key as FilterKey)}>
            <X aria-hidden="true" />
          </button>}
        </li>)}
      </ul>
      {filtersActive && <Button variant="ghost" size="sm" onClick={clearAllFilters}>Clear filters</Button>}
    </div>}

    <p className="tr-meta" aria-live="polite">
      {records
        ? <>
          <span className="tr-meta-count"><NumberTicker value={records.matching_count} className="tr-num" /> matching {records.matching_count === 1 ? 'request' : 'requests'}</span>
          <span>Source: {providerLabels[records.scope.provider]}</span>
          <span className="tr-mono">Snapshot #{records.as_of_commit_seq}</span>
        </>
        : <span>{loading ? 'Reading request history…' : 'Request history'}</span>}
      {lastRefreshedAt && <span>Updated {lastRefreshedAt}</span>}
    </p>

    {loading && !records && <div className="tr-state">
      <LoadingState label="Loading request records" detail="Reading saved prediction history…" skeletonRows={5} />
    </div>}

    {missingRun && <div className="tr-state">
      <UnavailableState
        title={mode === 'bulk' ? 'Batch not found' : 'Run not found'}
        detail={mode === 'bulk' ? 'This bulk batch could not be found.' : 'No saved run matches this run ID.'}
        action={<Button variant="outline" render={<Link href="/traffic" />}>Go to Request History</Button>}
      />
    </div>}

    {error && <div className="tr-state">
      <ErrorState
        title="Request records could not be loaded"
        detail={records ? `${error} Last confirmed update at ${lastRefreshedAt}.` : error}
        action={<Button variant="outline" onClick={retryLastQuery}>Retry</Button>}
      />
    </div>}

    {!missingRun && records && outcome === 'empty' && !error && <div className="tr-state">
      <EmptyState
        title={runId ? (mode === 'bulk' ? 'No saved requests for this batch' : 'No saved requests for this run') : 'No requests analyzed yet'}
        detail={runId ? 'Predictions committed for this run will appear here.' : 'Run a manual request, simulation, or bulk batch in Testing Lab to inspect saved predictions.'}
        action={runId
          ? <Button variant="outline" render={<Link href="/traffic" />}>Browse all request history</Button>
          : <Button render={<Link href="/testing" />}>Open Testing Lab</Button>}
      />
    </div>}

    {!missingRun && records && outcome === 'filtered-empty' && !error && <div className="tr-state">
      <EmptyState
        title="No requests match these filters"
        detail="Try a broader search or clear one or more filters."
        action={<Button variant="outline" onClick={clearAllFilters}>Clear filters</Button>}
      />
    </div>}

    {!missingRun && records && records.rows.length > 0 && <div className={loading ? 'tr-table-frame is-loading' : 'tr-table-frame'}>
      <TrafficTable
        rows={tableRows}
        caption="Saved request predictions and provenance"
        sort={{ by: sortBy, order: sortOrder, onSort: changeSort }}
      />
    </div>}

    {!missingRun && records && <Pagination className="tr-pagination">
      <span className="tr-page-label">
        {records.total_pages > 0
          ? <>Page <span className="tr-num">{records.page}</span> of <span className="tr-num">{records.total_pages}</span> · <span className="tr-num">{records.matching_count}</span> {records.matching_count === 1 ? 'result' : 'results'}</>
          : `${records.matching_count} results`}
      </span>
      <PaginationContent>
        <PaginationItem>
          <PaginationPrevious
            disabled={records.page <= 1}
            aria-disabled={loading || records.page <= 1 || undefined}
            onClick={() => goToPage(records.page - 1)}
          />
        </PaginationItem>
        <PaginationItem>
          <PaginationNext
            disabled={records.page >= records.total_pages}
            aria-disabled={loading || records.page >= records.total_pages || undefined}
            onClick={() => goToPage(records.page + 1)}
          />
        </PaginationItem>
      </PaginationContent>
    </Pagination>}
  </section>
}
