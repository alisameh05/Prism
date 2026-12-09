'use client'

import { useCallback, useContext, useEffect, useRef, useState } from 'react'
import { AlertCircle, FileSpreadsheet, Play, RefreshCw, Upload } from 'lucide-react'
import { NumberTicker } from '@/components/magicui/number-ticker'
import { TextShimmer } from '@/components/motion-primitives/text-shimmer'
import { Button } from '@/components/ui/button'
import { ModelSelectionContext } from '@/components/prism/app-shell'
import { BulkResults } from '@/components/prism/bulk-results'
import { PrismCard, PrismCardContent, PrismCardHeader, PrismCardTitle, PrismTable } from '@/components/prism/shared-ui'
import { StatusIndicator } from '@/components/prism/status-indicator'
import {
  clearBulkBinding, defaultBulkPageSize, isActiveBulkRun, readBulkBinding, readBulkRun, recoverBulkStart,
  retainBulkBinding, startBulkRun, type BulkRunSnapshot, type BulkStartRequest,
} from '@/lib/prism/bulk-runs'
import { maxCsvBytes, validateCsv, type BulkValidation } from '@/lib/prism/bulk-validation'

type UploadState =
  | { status: 'empty' }
  | { status: 'validating'; fileName: string }
  | { status: 'failed'; file: File; message: string; serviceUnavailable?: boolean }
  | { status: 'staged'; stage: BulkValidation; file: File; stageInvalidReason?: 'expired' | 'used' }

type StartStatus = 'restoring' | 'idle' | 'submitting' | 'checking' | 'uncertain' | 'retry-start'

const rejectionReasons = {
  blank_request: 'Blank request',
  request_too_large: 'Request exceeds 65,536 UTF-8 bytes',
}

export function BulkStaging() {
  const { selectedModel, unavailableReason, checkAvailability } = useContext(ModelSelectionContext)
  const [upload, setUpload] = useState<UploadState>({ status: 'empty' })
  const [retainedFile, setRetainedFile] = useState<File | null>(null)
  const [run, setRun] = useState<BulkRunSnapshot | null>(null)
  const [startStatus, setStartStatus] = useState<StartStatus>('restoring')
  const [storageUnavailable, setStorageUnavailable] = useState(false)
  const [runError, setRunError] = useState('')
  const [runNotice, setRunNotice] = useState('')
  const [paging, setPaging] = useState(false)
  const [pageError, setPageError] = useState('')
  const [dragging, setDragging] = useState(false)

  const input = useRef<HTMLInputElement>(null)
  const chooseButton = useRef<HTMLButtonElement>(null)
  const errorSummary = useRef<HTMLParagraphElement>(null)
  const runErrorSummary = useRef<HTMLParagraphElement>(null)
  const validation = useRef<AbortController | null>(null)
  const pageAbort = useRef<AbortController | null>(null)
  const pendingStart = useRef<BulkStartRequest | null>(null)
  const unconfirmedRunId = useRef<string | null>(null)
  const currentPage = useRef(1)
  const initialized = useRef(false)

  const activeRun = isActiveBulkRun(run)
  const busyWithRun = activeRun || startStatus !== 'idle'

  useEffect(() => () => {
    validation.current?.abort()
    pageAbort.current?.abort()
  }, [])

  useEffect(() => {
    if (upload.status === 'failed') errorSummary.current?.focus()
  }, [upload])

  useEffect(() => {
    if (runError) runErrorSummary.current?.focus()
  }, [runError])

  const commitRecoveredRun = useCallback((snapshot: BulkRunSnapshot) => {
    pendingStart.current = null
    unconfirmedRunId.current = null
    currentPage.current = snapshot.items.page
    setRun(snapshot)
    setRunNotice('')
    setPageError('')
    setStartStatus('idle')
    setUpload((previous) => (
      previous.status === 'staged' && previous.stage.staging_id === snapshot.input_source.staging_id
        ? { ...previous, stageInvalidReason: 'used' }
        : previous
    ))
    try {
      retainBulkBinding(window.sessionStorage, { runId: snapshot.run_id })
    } catch {
      setStorageUnavailable(true)
      setRunError('The browser could not save batch recovery state. Keep this tab open until the batch finishes.')
    }
  }, [])

  const verifyStartKey = useCallback(async (start: BulkStartRequest) => {
    setStartStatus('checking')
    const recovered = await recoverBulkStart(start.operation_key)
    if (recovered.kind === 'committed') {
      commitRecoveredRun(recovered.snapshot)
      return recovered.kind
    }
    if (recovered.kind === 'not_found') {
      setStartStatus('retry-start')
      setRunNotice(recovered.message)
      return recovered.kind
    }
    setStartStatus('uncertain')
    setRunNotice(recovered.message)
    return recovered.kind
  }, [commitRecoveredRun])

  const loadRunPage = useCallback(async (runId: string, page: number, { showBusy = true } = {}) => {
    pageAbort.current?.abort()
    const controller = new AbortController()
    pageAbort.current = controller
    if (showBusy) setPaging(true)
    setPageError('')
    const result = await readBulkRun(runId, page, defaultBulkPageSize, controller.signal)
    if (result.kind === 'aborted' || controller.signal.aborted) return { ok: false, message: '' }
    if (showBusy) setPaging(false)
    if (result.kind === 'run') {
      currentPage.current = result.snapshot.items.page
      setRun(result.snapshot)
      unconfirmedRunId.current = null
      return { ok: true, message: '' }
    }
    if (result.kind === 'not_found') {
      unconfirmedRunId.current = null
      try { clearBulkBinding(window.sessionStorage) } catch { /* Ignore */ }
      setRunError(result.message)
      return { ok: false, message: result.message }
    }
    setPageError(result.message)
    return { ok: false, message: result.message }
  }, [])

  useEffect(() => {
    if (initialized.current) return
    initialized.current = true
    try {
      const binding = readBulkBinding(window.sessionStorage)
      if (!binding) {
        setStartStatus('idle')
        return
      }
      if ('start' in binding) {
        pendingStart.current = binding.start
        void verifyStartKey(binding.start)
        return
      }
      unconfirmedRunId.current = binding.runId
      setStartStatus('checking')
      void readBulkRun(binding.runId, 1, defaultBulkPageSize).then((result) => {
        if (result.kind === 'run') {
          commitRecoveredRun(result.snapshot)
        } else if (result.kind === 'not_found') {
          unconfirmedRunId.current = null
          try { clearBulkBinding(window.sessionStorage) } catch { /* Ignore */ }
          setStartStatus('idle')
        } else if (result.kind === 'error') {
          setStartStatus('uncertain')
          setRunNotice(result.message)
        }
      })
    } catch {
      setStorageUnavailable(true)
      setStartStatus('idle')
      setRunError('The browser could not read bulk batch recovery state. Restore session storage and reload.')
    }
  }, [commitRecoveredRun, verifyStartKey])

  const runId = run?.run_id
  const runState = run?.state
  const pollingInFlight = useRef(false)
  useEffect(() => {
    if (!runId || (runState !== 'starting' && runState !== 'running') || startStatus !== 'idle') return
    let active = true
    const interval = window.setInterval(() => {
      if (!active || pollingInFlight.current) return
      pollingInFlight.current = true
      void loadRunPage(runId, currentPage.current, { showBusy: false }).finally(() => {
        pollingInFlight.current = false
      })
    }, 600)
    return () => {
      active = false
      pollingInFlight.current = false
      window.clearInterval(interval)
    }
  }, [runId, runState, startStatus, loadRunPage])

  function resetRunState() {
    pageAbort.current?.abort()
    setRun(null)
    setRunError('')
    setRunNotice('')
    setPageError('')
    try { clearBulkBinding(window.sessionStorage) } catch { /* Ignore */ }
  }

  async function chooseFile(file?: File) {
    if (!file || busyWithRun) return
    validation.current?.abort()
    const controller = new AbortController()
    validation.current = controller
    setRetainedFile(file)
    resetRunState()

    if (file.size > maxCsvBytes) {
      setUpload({ status: 'failed', file, message: 'CSV exceeds the 5 MiB limit.' })
      return
    }

    setUpload({ status: 'validating', fileName: file.name })
    const result = await validateCsv(file, controller.signal)
    if (controller.signal.aborted) return
    setUpload('stage' in result
      ? { status: 'staged', stage: result.stage, file }
      : { status: 'failed', file, ...result })
  }

  function removeFile() {
    if (busyWithRun) return
    validation.current?.abort()
    setUpload({ status: 'empty' })
    setRetainedFile(null)
    resetRunState()
    chooseButton.current?.focus()
  }

  async function dispatchStart(start: BulkStartRequest) {
    pendingStart.current = start
    setStartStatus('submitting')
    setRunError('')
    setRunNotice('')
    setPageError('')
    try {
      retainBulkBinding(window.sessionStorage, { start })
    } catch {
      pendingStart.current = null
      setStartStatus('idle')
      setRunError('The browser could not retain this batch for recovery. Enable session storage and try again.')
      return
    }

    const result = await startBulkRun(start)
    if (result.kind === 'run') {
      commitRecoveredRun(result.snapshot)
      return
    }
    if (result.kind === 'stage_expired' || result.kind === 'stage_used') {
      pendingStart.current = null
      setStartStatus('idle')
      try { clearBulkBinding(window.sessionStorage) } catch { /* Ignore */ }
      setUpload((previous) => previous.status === 'staged'
        ? { ...previous, stageInvalidReason: result.kind === 'stage_expired' ? 'expired' : 'used' }
        : previous)
      setRunError(result.message)
      return
    }
    if (result.kind === 'rejected') {
      pendingStart.current = null
      setStartStatus('idle')
      try { clearBulkBinding(window.sessionStorage) } catch { /* Ignore */ }
      setRunError(result.message)
      if (result.refreshModel) void checkAvailability()
      return
    }

    const recovery = await verifyStartKey(start)
    if (result.message && recovery !== 'committed') setRunNotice(result.message)
  }

  function startBatch() {
    if (
      busyWithRun || storageUnavailable ||
      upload.status !== 'staged' || upload.stageInvalidReason ||
      upload.stage.staging_id === run?.input_source.staging_id ||
      upload.stage.usable_records < 1 || selectedModel?.status !== 'ready'
    ) return

    void dispatchStart({
      operation_key: crypto.randomUUID(),
      staging_id: upload.stage.staging_id,
      model_id: selectedModel.id,
      expected_model_version: selectedModel.revision,
      expected_source: selectedModel.source,
    })
  }

  async function reconcileStart(retry = false) {
    if (startStatus !== 'uncertain' && startStatus !== 'retry-start') return
    if (pendingStart.current) {
      const recovered = await verifyStartKey(pendingStart.current)
      if (recovered === 'not_found' && retry && pendingStart.current) {
        await dispatchStart(pendingStart.current)
      }
      return
    }
    if (unconfirmedRunId.current) {
      setStartStatus('checking')
      const loaded = await loadRunPage(unconfirmedRunId.current, currentPage.current)
      if (loaded.ok || unconfirmedRunId.current === null) {
        setStartStatus('idle')
      } else {
        setStartStatus('uncertain')
        if (loaded.message) setRunNotice(loaded.message)
      }
    }
  }

  const stage = upload.status === 'staged' ? upload.stage : null
  const previewStage = stage ?? (run ? { staging_id: run.input_source.staging_id, ...run.validation } : null)
  const failure = upload.status === 'failed' ? upload : null
  const selectedName = stage?.file_name ?? failure?.file.name ?? (upload.status === 'validating' ? upload.fileName : null) ?? run?.input_source.file_name ?? null
  const validating = upload.status === 'validating'
  const uploadDescription = failure ? 'csv-format-help csv-upload-error' : 'csv-format-help'
  const canStart = Boolean(
    !busyWithRun && !storageUnavailable &&
    upload.status === 'staged' && !upload.stageInvalidReason &&
    upload.stage.staging_id !== run?.input_source.staging_id &&
    upload.stage.usable_records >= 1 && selectedModel?.status === 'ready',
  )
  const canRevalidate = Boolean(
    !busyWithRun && retainedFile && (
      (upload.status === 'staged' && upload.stageInvalidReason) ||
      (run && !activeRun) ||
      (upload.status === 'staged' && runError)
    ),
  )

  let startHint = 'Validate a CSV with at least one usable request to prepare a batch.'
  if (storageUnavailable) startHint = 'Enable browser session storage before starting a batch.'
  else if (startStatus === 'submitting') startHint = 'Starting bulk batch…'
  else if (startStatus === 'checking') startHint = 'Checking batch status…'
  else if (activeRun) startHint = 'Batch is running. New uploads and starts are held until it settles.'
  else if (upload.status === 'staged' && upload.stageInvalidReason === 'expired') startHint = 'This stage expired before admission. Revalidate or choose a CSV for a new stage.'
  else if (upload.status === 'staged' && (upload.stageInvalidReason === 'used' || upload.stage.staging_id === run?.input_source.staging_id)) startHint = 'This stage has already been claimed. Revalidate or choose a CSV for a new batch.'
  else if (run && !activeRun && upload.status !== 'staged') startHint = 'Deliberate reruns require a newly validated stage and a fresh start.'
  else if (selectedModel?.status !== 'ready') startHint = `${unavailableReason ?? 'No model is ready.'} Choose a ready model to analyze a CSV.`
  else if (upload.status === 'staged') startHint = `Ready to analyze ${upload.stage.usable_records} usable ${upload.stage.usable_records === 1 ? 'request' : 'requests'} with ${selectedModel.label} (${selectedModel.revision}).`

  return (
    <div className="tl-bulk">
      <div className="tl-bulk-stage">
        <PrismCard>
          <PrismCardHeader>
            <div className="tl-card-heading">
              <PrismCardTitle>CSV file</PrismCardTitle>
              <p className="tl-card-description">Each usable row is analyzed by the selected model and saved like a manual request.</p>
            </div>
          </PrismCardHeader>
          <PrismCardContent>
            <input
              ref={input} className="tl-file-input" type="file" accept=".csv,text/csv"
              aria-label="CSV file" aria-describedby={uploadDescription} tabIndex={-1}
              disabled={busyWithRun}
              onChange={(event) => { void chooseFile(event.currentTarget.files?.[0]); event.currentTarget.value = '' }}
            />
            <button
              ref={chooseButton} className="tl-dropzone" type="button" aria-describedby={uploadDescription}
              disabled={busyWithRun} data-dragging={dragging || undefined}
              onClick={() => input.current?.click()}
              onDragEnter={(event) => { event.preventDefault(); if (!busyWithRun) setDragging(true) }}
              onDragOver={(event) => event.preventDefault()}
              onDragLeave={(event) => { if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setDragging(false) }}
              onDrop={(event) => { event.preventDefault(); setDragging(false); void chooseFile(event.dataTransfer.files[0]) }}
            >
              <span className="tl-dropzone-icon"><Upload aria-hidden="true" /></span>
              <strong>{dragging ? 'Release to validate file' : selectedName ? 'Choose another CSV' : 'Choose CSV'}</strong>
              <span>{dragging ? 'The file stays on this device' : 'or drop a CSV file here'}</span>
            </button>
            {selectedName && <p className="tl-file-line">
              <FileSpreadsheet aria-hidden="true" />
              <span className="tl-file-name">{selectedName}</span>
              {validating && <TextShimmer className="tl-file-state">Validating…</TextShimmer>}
            </p>}
            {failure && <p id="csv-upload-error" ref={errorSummary} tabIndex={-1} className="tl-inline-error" role="alert">
              <AlertCircle aria-hidden="true" />
              <span>{failure.serviceUnavailable && <><strong>Local service unavailable.</strong> </>}{failure.message} Choose another file to continue.</span>
            </p>}
            {runError && <p ref={runErrorSummary} tabIndex={-1} className="tl-inline-error" role="alert">
              <AlertCircle aria-hidden="true" />
              <span>{runError}</span>
            </p>}
            {runNotice && <p className="tl-note" role="status">{runNotice}</p>}
            <div className="tl-actions tl-bulk-actions">
              {failure?.serviceUnavailable && <Button variant="secondary" disabled={busyWithRun} onClick={() => {
                chooseButton.current?.focus()
                void chooseFile(failure.file)
              }}>Retry</Button>}
              {canRevalidate && retainedFile && <Button variant="secondary" onClick={() => void chooseFile(retainedFile)}>
                <RefreshCw aria-hidden="true" />
                {run ? 'Revalidate for new batch' : 'Revalidate CSV'}
              </Button>}
              {(startStatus === 'uncertain' || startStatus === 'retry-start') && (
                <Button variant="secondary" onClick={() => void reconcileStart(false)}>Check batch status</Button>
              )}
              {startStatus === 'retry-start' && (
                <Button onClick={() => void reconcileStart(true)}>Retry original start</Button>
              )}
              <Button variant="ghost" onClick={removeFile} disabled={busyWithRun || (!selectedName && !run)}>Remove file</Button>
              <Button
                size="lg"
                className="tl-bulk-start"
                disabled={!canStart}
                loading={startStatus === 'submitting'}
                aria-describedby="bulk-start-status"
                onClick={startBatch}
              >
                <Play aria-hidden="true" />Analyze CSV
              </Button>
            </div>
            <p id="bulk-start-status" className="tl-note">{startHint}</p>
            <div id="csv-format-help" className="tl-format">
              <h3 className="tl-format-title">Accepted format</h3>
              <ul>
                <li>One request column: <code>Full_HTTP_Request</code>, <code>request</code>, <code>raw_request</code> or <code>http_request</code>.</li>
                <li>Optional reference label: <code>Label</code>, <code>reference_label</code> or <code>class</code>. Headers are case-insensitive; extra columns are ignored.</li>
                <li>UTF-8, up to 5 MiB per file (5 MiB plus 64 KiB per multipart upload), 1,000 data records, 65,536 UTF-8 bytes per request.</li>
                <li>Quote requests that span lines. The header is record 1, and a quoted multiline request is one record.</li>
              </ul>
              <pre className="tl-code-block"><code>{'Full_HTTP_Request,Label\n"GET / HTTP/1.1\nHost: local.test",normal'}</code></pre>
            </div>
          </PrismCardContent>
        </PrismCard>
        <PrismCard>
          <PrismCardHeader><PrismCardTitle>Validation preview</PrismCardTitle></PrismCardHeader>
          <PrismCardContent>
            <div className="tl-note" role="status">
              {validating
                ? <StatusIndicator status="processing" label="Validating CSV…" />
                : previewStage
                  ? `CSV ${upload.status === 'staged' && upload.stageInvalidReason ? upload.stageInvalidReason : 'staged'}. ${previewStage.usable_records} usable of ${previewStage.data_records} data records. ${previewStage.rejected_records} rejected.`
                  : 'No CSV staged. Choose a file to see its usable rows, rejected rows and label coverage here.'}
            </div>
            <div aria-busy={validating}>
              {previewStage && <>
                <dl className="tl-counts">
                  <div className="tl-count"><dt>Data records</dt><dd><NumberTicker value={previewStage.data_records} /></dd></div>
                  <div className="tl-count"><dt>Usable requests</dt><dd><NumberTicker value={previewStage.usable_records} /></dd></div>
                  <div className="tl-count"><dt>Rejected</dt><dd><NumberTicker value={previewStage.rejected_records} /></dd></div>
                </dl>
                <p className="tl-note tl-run-identity">Stage ID <code>{previewStage.staging_id}</code></p>
                <div className="tl-coverage">
                  <h3 className="tl-format-title">Reference labels for usable records</h3>
                  <dl className="tl-counts">
                    <div className="tl-count"><dt>Eligible</dt><dd><NumberTicker value={previewStage.label_coverage.eligible_count} /></dd></div>
                    <div className="tl-count"><dt>Missing label</dt><dd><NumberTicker value={previewStage.label_coverage.absent_count} /></dd></div>
                    <div className="tl-count"><dt>Unknown label</dt><dd><NumberTicker value={previewStage.label_coverage.unrecognized_count} /></dd></div>
                  </dl>
                  <p className="tl-note">Usable requests with missing or unknown labels can still be predicted. Evaluation uses eligible labels only.</p>
                </div>
                {previewStage.rejections.length > 0 && <div className="prism-table-wrap tl-table-wrap">
                  <PrismTable className="tl-table">
                    <caption>Rejected CSV records</caption>
                    <thead><tr><th scope="col" className="numeric">Record</th><th scope="col">Reason</th></tr></thead>
                    <tbody>{previewStage.rejections.map(({ record_number, reason }) => <tr key={record_number}>
                      <td className="numeric">{record_number}</td><td>{rejectionReasons[reason]}</td>
                    </tr>)}</tbody>
                  </PrismTable>
                </div>}
              </>}
            </div>
          </PrismCardContent>
        </PrismCard>
      </div>
      {run && (
        <BulkResults
          run={run}
          paging={paging}
          pageError={pageError}
          onPageChange={(page) => { void loadRunPage(run.run_id, page) }}
          onRetryPage={() => { void loadRunPage(run.run_id, currentPage.current) }}
        />
      )}
    </div>
  )
}
