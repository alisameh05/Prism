'use client'

import { useEffect, useRef, useState } from 'react'
import Link from 'next/link'
import { AlertCircle, FileText, FlaskConical } from 'lucide-react'
import { AnimatePresence, motion, useReducedMotion } from 'motion/react'
import { AnimatedGroup } from '@/components/motion-primitives/animated-group'
import { TextShimmer } from '@/components/motion-primitives/text-shimmer'
import { PrismCard, PrismCardContent, PrismCardHeader, PrismCardTitle } from '@/components/prism/shared-ui'
import { StatusIndicator } from '@/components/prism/status-indicator'
import { AlertDialog, AlertDialogClose, AlertDialogDescription, AlertDialogFooter, AlertDialogPopup, AlertDialogTitle } from '@/components/ui/alert-dialog'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Meter } from '@/components/ui/meter'
import { Skeleton } from '@/components/ui/skeleton'
import { manualExample } from '@/lib/prism/manual-example'
import {
  clearManualAttempt, type ManualAttempt, type ManualPrediction, readManualAttempt,
  recoverManualPrediction, retainManualAttempt, submitManualPrediction, validateManualRequest,
} from '@/lib/prism/manual-prediction'
import { type ModelAvailability, modelFamilies } from '@/lib/prism/model-discovery'
import { modelIdentity, shortRevision } from '@/lib/prism/model-identity'
import { prismDuration, prismEase } from '@/lib/prism/motion'

type ReadyModel = Extract<ModelAvailability, { status: 'ready' }>
type Result = { attempt: ManualAttempt; prediction: ManualPrediction }
type OperationStatus = { kind: 'retry' | 'blocked'; message: string }
type Work = 'restoring' | 'analyzing' | 'checking'

function matchesModel(attempt: ManualAttempt, model: ModelAvailability | null) {
  return model?.status === 'ready' && model.id === attempt.model_id &&
    model.revision === attempt.expected_model_version && model.source === attempt.expected_source
}

/**
 * The result figure: the request ray enters the prism and leaves as the one band of the model that
 * produced this prediction, ending at the verdict. It draws once per new result.
 */
function ResultRay({ modelId }: { modelId: ManualPrediction['model_id'] }) {
  const reduce = useReducedMotion()
  return (
    <div className="tl-result-ray" aria-hidden="true">
      <svg viewBox="0 0 48 24" width="48" height="24" focusable="false">
        <motion.path
          d="M0 12H34" className="dispersion-ray"
          initial={reduce ? false : { pathLength: 0 }} animate={{ pathLength: 1 }}
          transition={reduce ? { duration: 0 } : { duration: prismDuration.fast, ease: prismEase.out }}
        />
        <path d="M30 21 37 3 44 21Z" className="dispersion-prism" />
      </svg>
      <motion.span
        className="tl-result-band"
        style={{ background: modelIdentity[modelId].band, originX: 0 }}
        initial={reduce ? false : { scaleX: 0 }}
        animate={{ scaleX: 1 }}
        transition={reduce ? { duration: 0 } : { duration: prismDuration.draw * 0.6, ease: prismEase.out, delay: prismDuration.fast }}
      />
    </div>
  )
}

export function PredictionPanel({ prediction, previous }: { prediction: ManualPrediction; previous: boolean }) {
  const receipt = prediction.save_receipt
  const malicious = prediction.classification === 'malicious'
  const family = modelFamilies.find((model) => model.id === prediction.model_id)
  const confidence = `${(prediction.confidence * 100).toFixed(1)}%`
  return <section className="tl-result" aria-label="Manual prediction result" data-previous={previous || undefined}>
    <div className="tl-result-head">
      <h3>{previous ? 'Previous analysis' : 'Prediction result'}</h3>
      {previous && <Badge variant="information" size="sm">Input or model changed</Badge>}
    </div>
    <ResultRay modelId={prediction.model_id} />
    <AnimatedGroup className="tl-result-body" stagger={0.09} delay={0.32}>
      <StatusIndicator status={malicious ? 'malicious' : 'legitimate'} label={malicious ? 'Malicious' : 'Legitimate'} className="tl-result-verdict" />
      <p className="tl-result-class"><span className="sr-only">Predicted class: </span>{prediction.class_label}</p>
      <dl className="tl-result-stats">
        <div className="tl-result-stat">
          <dt>Model confidence estimate</dt>
          <dd>{confidence}</dd>
          <Meter value={prediction.confidence} label="Model confidence estimate" />
          <small className="tl-unit">How strongly this model favors the class. It does not guarantee the verdict is correct.</small>
        </div>
        <div className="tl-result-stat">
          <dt>Inference duration</dt>
          <dd>{prediction.inference_time_ms.toFixed(3)}<span className="tl-unit"> ms</span></dd>
        </div>
      </dl>
      <p className="tl-result-provenance">
        <span className="tl-band-swatch" style={{ background: modelIdentity[prediction.model_id].band }} aria-hidden="true" />
        <span className="tl-provenance-name">{family?.label}</span>
        {prediction.source === 'trained' ? <span>Trained model</span> : <Badge variant="mock" size="sm">Development mock</Badge>}
        <span className="tl-mono" title={prediction.model_version}>
          <span aria-hidden="true">rev {shortRevision(prediction.model_version)}</span>
          <span className="sr-only">Revision {prediction.model_version}</span>
        </span>
      </p>
      {receipt.save_status === 'saved' ? <div className="tl-result-saved">
        <p className="tl-note">Prediction saved. These links open the saved dashboard records.</p>
        <div className="tl-actions">
          <Button variant="secondary" render={<Link href={`/traffic/requests/${encodeURIComponent(receipt.request_id)}`} />}>View saved request</Button>
          {receipt.alert_id && <Button variant="secondary" render={<Link href={`/threats/alerts/${encodeURIComponent(receipt.alert_id)}`} />}>View alert</Button>}
        </div>
      </div> : <p className="tl-note tl-note-warning">{receipt.save_status === 'failed'
        ? 'Prediction complete. Result could not be saved.'
        : 'Prediction complete. Save status is unconfirmed.'}</p>}
    </AnimatedGroup>
  </section>
}

/** Before the first result: the figure with nothing passing through it yet. */
function ResultPlaceholder({ analyzing, pending }: { analyzing: boolean; pending: boolean }) {
  if (analyzing) {
    return <div className="tl-result-waiting" aria-busy="true">
      <TextShimmer as="p" className="tl-waiting-label">Analyzing request…</TextShimmer>
      <Skeleton className="tl-skeleton-badge" />
      <Skeleton className="tl-skeleton-title" />
      <div className="tl-skeleton-stats"><Skeleton /><Skeleton /></div>
    </div>
  }
  return <div className="tl-result-empty">
    <svg className="tl-empty-figure" viewBox="0 0 120 40" aria-hidden="true" focusable="false">
      <path d="M0 20H46" className="tl-empty-ray" />
      <path d="M42 34 52 6 62 34Z" className="dispersion-prism" />
      <path d="M62 20H120" className="tl-empty-ray" />
    </svg>
    <strong>{pending ? 'Analysis outcome pending' : 'No request analyzed yet'}</strong>
    {!pending && <span>The verdict, predicted class, model confidence estimate and inference duration appear here after analysis.</span>}
  </div>
}

export function ManualAnalysis({ model, availableModels }: {
  model: ModelAvailability | null
  availableModels: readonly ModelAvailability[]
}) {
  const [request, setRequest] = useState('')
  const [loadedSample, setLoadedSample] = useState(false)
  const [inputError, setInputError] = useState('')
  const [error, setError] = useState('')
  const [work, setWork] = useState<Work | null>('restoring')
  const [storageUnavailable, setStorageUnavailable] = useState(false)
  const [staleModels, setStaleModels] = useState<Partial<Record<ManualAttempt['model_id'], ReadyModel>>>({})
  const [status, setStatus] = useState<OperationStatus | null>(null)
  const [result, setResult] = useState<Result | null>(null)
  const [isPrevious, setIsPrevious] = useState(false)
  const pending = useRef<ManualAttempt | null>(null)
  const working = useRef(true)
  const initialized = useRef(false)
  const editor = useRef<HTMLTextAreaElement>(null)
  const keepButton = useRef<HTMLButtonElement>(null)
  const sampleButton = useRef<HTMLButtonElement>(null)
  const replacing = useRef(false)
  const [confirmOpen, setConfirmOpen] = useState(false)

  function updateRequest(text: string, fromSample = false) {
    if (text !== request) setIsPrevious(true)
    setRequest(text)
    setLoadedSample(fromSample)
    setInputError('')
  }

  function loadSample() {
    updateRequest(manualExample.requestText, true)
    editor.current?.focus()
  }

  function chooseSample() {
    if (!request.length) {
      loadSample()
      return
    }
    replacing.current = false
    setConfirmOpen(true)
  }

  function finishAttempt(attempt: ManualAttempt) {
    pending.current = null
    setStatus(null)
    try {
      clearManualAttempt(window.sessionStorage, attempt.operation_key)
    } catch {
      setError('The browser could not clear the saved recovery information. A reload may check this attempt again.')
    }
  }

  function showPrediction(attempt: ManualAttempt, prediction: ManualPrediction) {
    setResult({ attempt, prediction })
    setIsPrevious(false)
    if (prediction.save_receipt.save_status === 'saved') finishAttempt(attempt)
  }

  async function checkAttempt(attempt: ManualAttempt) {
    const recovered = await recoverManualPrediction(attempt)
    if (recovered.kind === 'committed') showPrediction(attempt, recovered.prediction)
    else setStatus(recovered)
    return recovered.kind
  }

  function stopWorking() {
    working.current = false
    setWork(null)
  }

  useEffect(() => {
    if (initialized.current) return
    initialized.current = true
    try {
      const attempt = readManualAttempt(window.sessionStorage)
      if (attempt) {
        pending.current = attempt
        setRequest(attempt.request_text)
        setWork('checking')
        void checkAttempt(attempt).finally(stopWorking)
        return
      }
    } catch {
      setStorageUnavailable(true)
      setError('The browser could not read manual analysis recovery information. Restore session storage and reload this page.')
    }
    stopWorking()
  }, [])

  const changedModel = result !== null && model !== null && !matchesModel(result.attempt, model)
  useEffect(() => {
    if (changedModel) setIsPrevious(true)
  }, [changedModel, result])

  async function dispatch(attempt: ManualAttempt) {
    const submitted = await submitManualPrediction(attempt)
    if (submitted.kind === 'rejected') {
      const attemptedModel = modelFamilies.find(({ id }) => id === attempt.model_id)
      setError(submitted.refreshModel
        ? `${submitted.message} (${attemptedModel?.label} · ${attempt.expected_model_version})`
        : submitted.message)
      const staleModel = availableModels.find((entry): entry is ReadyModel => matchesModel(attempt, entry))
      if (submitted.refreshModel && staleModel) {
        setStaleModels((previousModels) => ({ ...previousModels, [staleModel.id]: staleModel }))
      }
      finishAttempt(attempt)
      return
    }
    if (submitted.kind === 'prediction') {
      showPrediction(attempt, submitted.prediction)
      const saveStatus = submitted.prediction.save_receipt.save_status
      if (saveStatus === 'saved') return
      if (saveStatus === 'failed') {
        setStatus({ kind: 'retry', message: 'You can retry the original submission.' })
        return
      }
    }
    setWork('checking')
    const state = await checkAttempt(attempt)
    if (submitted.kind === 'check' && submitted.message && state !== 'committed') setError(submitted.message)
  }

  async function analyze() {
    if (working.current || pending.current || storageUnavailable || model?.status !== 'ready' || model === staleModels[model.id]) return
    const validationError = validateManualRequest(request)
    if (validationError) {
      setInputError(validationError)
      editor.current?.focus()
      return
    }
    const attempt: ManualAttempt = {
      operation_key: crypto.randomUUID(),
      request_text: request,
      model_id: model.id,
      expected_model_version: model.revision,
      expected_source: model.source,
    }
    try {
      retainManualAttempt(window.sessionStorage, attempt)
    } catch {
      setError('The browser could not retain this analysis for recovery. Enable session storage and try again.')
      return
    }
    pending.current = attempt
    working.current = true
    setError('')
    setWork('analyzing')
    setIsPrevious(true)
    try {
      await dispatch(attempt)
    } finally {
      stopWorking()
    }
  }

  async function reconcile(retry = false) {
    const attempt = pending.current
    if (working.current || !attempt || (retry && status?.kind !== 'retry')) return
    working.current = true
    setError('')
    setWork('checking')
    try {
      if (await checkAttempt(attempt) === 'retry' && retry) {
        setWork('analyzing')
        await dispatch(attempt)
      }
    } finally {
      stopWorking()
    }
  }

  const previous = result !== null && (
    isPrevious || changedModel || request !== result.attempt.request_text
  )
  const analysisBlocked = Boolean(work || status || storageUnavailable || !model || model.status !== 'ready' || model === staleModels[model.id])
  const analyzing = work === 'analyzing'
  return <div className="tl-manual">
    <PrismCard className="tl-editor-card">
      <PrismCardHeader>
        <div className="tl-card-head">
          <PrismCardTitle>HTTP request</PrismCardTitle>
          <Button ref={sampleButton} variant="outline" size="sm" onClick={chooseSample} disabled={Boolean(work)}><FileText aria-hidden="true" />Load sample</Button>
        </div>
      </PrismCardHeader>
      <PrismCardContent>
        <label className="tl-field-label" htmlFor="manual-request">Raw HTTP request</label>
        <p id="manual-sample-source" className="tl-sample-source" role="status">{loadedSample ? manualExample.provenance : ''}</p>
        <textarea
          ref={editor}
          id="manual-request"
          className="tl-request-editor"
          spellCheck={false}
          value={request}
          readOnly={Boolean(work)}
          placeholder={'GET /search?q=… HTTP/1.1\nHost: local.test'}
          onChange={(event) => updateRequest(event.target.value)}
          aria-invalid={Boolean(inputError)}
          aria-describedby={inputError ? 'manual-request-help manual-sample-source manual-request-error' : 'manual-request-help manual-sample-source'}
        />
        <div className="tl-editor-footer">
          <p id="manual-request-help">Request line, headers and any body. Up to 65,536 UTF-8 bytes.</p>
          <Button size="lg" onClick={() => void analyze()} disabled={analysisBlocked} loading={analyzing || work === 'checking'}>
            <FlaskConical aria-hidden="true" />Analyze request
          </Button>
        </div>
        {inputError && <p id="manual-request-error" className="tl-inline-error" role="alert"><AlertCircle aria-hidden="true" />{inputError}</p>}
        {error && <p className="tl-inline-error" role="alert"><AlertCircle aria-hidden="true" />{error}</p>}
        <p className="tl-note" role="status">{work === 'checking' ? 'Checking the original analysis status…' : work ? '' : status?.message}</p>
        {status && <div className="tl-actions">
          <Button variant="secondary" disabled={Boolean(work)} onClick={() => void reconcile()}>Check analysis status</Button>
          {status.kind === 'retry' && <Button disabled={Boolean(work)} onClick={() => void reconcile(true)}>Retry original analysis</Button>}
        </div>}
      </PrismCardContent>
      <AlertDialog open={confirmOpen} onOpenChange={setConfirmOpen}>
        <AlertDialogPopup
          initialFocus={keepButton}
          finalFocus={() => (replacing.current ? editor.current : sampleButton.current)}
        >
          <AlertDialogTitle>Replace request text?</AlertDialogTitle>
          <AlertDialogDescription>Loading the bundled example replaces the current request text. Nothing is analyzed until you press Analyze request.</AlertDialogDescription>
          <AlertDialogFooter>
            <AlertDialogClose render={<Button ref={keepButton} variant="secondary" />}>Keep current text</AlertDialogClose>
            <Button onClick={() => { replacing.current = true; setConfirmOpen(false); loadSample() }}>Replace with sample</Button>
          </AlertDialogFooter>
        </AlertDialogPopup>
      </AlertDialog>
    </PrismCard>
    <PrismCard className="tl-output-card">
      <PrismCardHeader>
        <div className="tl-card-head">
          <PrismCardTitle>Prediction</PrismCardTitle>
          {analyzing && result && <TextShimmer className="tl-waiting-inline">Analyzing request…</TextShimmer>}
        </div>
      </PrismCardHeader>
      <PrismCardContent>
        <div aria-live="polite">
          <AnimatePresence mode="wait" initial={false}>
            <motion.div
              key={result ? result.prediction.save_receipt.operation_key : analyzing ? 'analyzing' : 'empty'}
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              transition={{ duration: prismDuration.fast, ease: prismEase.out }}
            >
              {result ? <PredictionPanel prediction={result.prediction} previous={previous} />
                : <ResultPlaceholder analyzing={analyzing} pending={Boolean(status)} />}
            </motion.div>
          </AnimatePresence>
        </div>
      </PrismCardContent>
    </PrismCard>
  </div>
}
