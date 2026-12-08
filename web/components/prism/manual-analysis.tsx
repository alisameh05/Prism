'use client'

import { type MouseEvent, useEffect, useRef, useState } from 'react'
import Link from 'next/link'
import { AlertCircle, FlaskConical, LoaderCircle } from 'lucide-react'
import { PrismCard, PrismCardContent, PrismCardHeader, PrismCardTitle } from '@/components/prism/shared-ui'
import { manualExample } from '@/lib/prism/manual-example'
import {
  clearManualAttempt, type ManualAttempt, type ManualPrediction, readManualAttempt,
  recoverManualPrediction, retainManualAttempt, submitManualPrediction, validateManualRequest,
} from '@/lib/prism/manual-prediction'
import { type ModelAvailability, modelFamilies } from '@/lib/prism/model-discovery'

type ReadyModel = Extract<ModelAvailability, { status: 'ready' }>
type Result = { attempt: ManualAttempt; prediction: ManualPrediction }
type OperationStatus = { kind: 'retry' | 'blocked'; message: string }
type Work = 'restoring' | 'analyzing' | 'checking'

function matchesModel(attempt: ManualAttempt, model: ModelAvailability | null) {
  return model?.status === 'ready' && model.id === attempt.model_id &&
    model.revision === attempt.expected_model_version && model.source === attempt.expected_source
}

export function PredictionPanel({ prediction, previous }: { prediction: ManualPrediction; previous: boolean }) {
  const receipt = prediction.save_receipt
  const malicious = prediction.classification === 'malicious'
  return <section className="lab-result" aria-label="Manual prediction result">
    <div className="lab-result-head">
      <h3>{previous ? 'Previous analysis' : 'Prediction result'}</h3>
      <span className={`lab-class-pill ${malicious ? 'is-malicious' : 'is-legitimate'}`}>{malicious ? 'Malicious' : 'Normal'}</span>
    </div>
    <div className="lab-result-stats">
      <div><span>Predicted class</span><strong className="[overflow-wrap:anywhere]">{prediction.class_label}</strong></div>
      <div><span>Confidence estimate</span><strong>{(prediction.confidence * 100).toFixed(1)}%</strong></div>
      <div><span>Inference duration</span><strong>{prediction.inference_time_ms.toFixed(3)} ms</strong></div>
    </div>
    <p className="lab-result-footnote">{modelFamilies.find((model) => model.id === prediction.model_id)?.label} · {prediction.source === 'trained' ? 'Trained model' : 'Development mock'} · Revision <code className="[overflow-wrap:anywhere]">{prediction.model_version}</code></p>
    {receipt.save_status === 'saved' ? <>
      <p className="lab-status-message">Prediction saved. Links open the saved dashboard records.</p>
      <div className="lab-control-row">
        <Link className="lab-button" href={`/traffic/requests/${encodeURIComponent(receipt.request_id)}`}>View saved request</Link>
        {receipt.alert_id && <Link className="lab-button" href={`/threats/alerts/${encodeURIComponent(receipt.alert_id)}`}>View alert</Link>}
      </div>
    </> : <p className="lab-status-message">{receipt.save_status === 'failed'
      ? 'Prediction complete. Result could not be saved.'
      : 'Prediction complete. Save status is unconfirmed.'}</p>}
  </section>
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
  const replaceDialog = useRef<HTMLDialogElement>(null)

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

  function chooseSample(event: MouseEvent<HTMLButtonElement>) {
    if (!request.length) {
      loadSample()
      return
    }
    // The native dialog restores focus to the element focused before it opened.
    event.currentTarget.focus()
    replaceDialog.current?.showModal()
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
  return <div className="lab-mode-layout">
    <PrismCard>
      <PrismCardHeader>
        <div className="lab-card-title-row">
          <PrismCardTitle>Request editor</PrismCardTitle>
          <button type="button" className="lab-button lab-sample-button" onClick={chooseSample} disabled={Boolean(work)}>Load sample</button>
        </div>
      </PrismCardHeader>
      <PrismCardContent>
        <label className="lab-field-label" htmlFor="manual-request">Raw HTTP request</label>
        <p id="manual-sample-source" className="lab-description lab-sample-source" role="status">{loadedSample ? manualExample.provenance : ''}</p>
        <textarea
          ref={editor}
          id="manual-request"
          className="lab-textarea lab-request-editor"
          spellCheck={false}
          value={request}
          readOnly={Boolean(work)}
          onChange={(event) => updateRequest(event.target.value)}
          aria-invalid={Boolean(inputError)}
          aria-describedby={inputError ? 'manual-request-help manual-sample-source manual-request-error' : 'manual-request-help manual-sample-source'}
        />
        <div className="lab-editor-footer">
          <p id="manual-request-help">Enter the request line, headers and any body. Limit 65,536 UTF-8 bytes.</p>
          <button type="button" className="lab-button lab-button-primary" onClick={() => void analyze()} disabled={analysisBlocked}>
            {work ? <LoaderCircle className="lab-spin" aria-hidden="true" /> : <FlaskConical aria-hidden="true" />}
            {work === 'analyzing' ? 'Analyzing…' : 'Analyze request'}
          </button>
        </div>
        {inputError && <p id="manual-request-error" className="lab-inline-error" role="alert"><AlertCircle aria-hidden="true" />{inputError}</p>}
        {error && <p className="lab-inline-error" role="alert"><AlertCircle aria-hidden="true" />{error}</p>}
        <p className="lab-status-message" role="status">{work === 'checking' ? 'Checking the original analysis status…' : work ? '' : status?.message}</p>
        {status && <div className="lab-control-row">
          <button type="button" className="lab-button" disabled={Boolean(work)} onClick={() => void reconcile()}>Check analysis status</button>
          {status.kind === 'retry' && <button type="button" className="lab-button" disabled={Boolean(work)} onClick={() => void reconcile(true)}>Retry original analysis</button>}
        </div>}
      </PrismCardContent>
      <dialog ref={replaceDialog} className="prism-dialog lab-replace-dialog" aria-labelledby="replace-request-title" aria-describedby="replace-request-help">
        <h3 id="replace-request-title" className="prism-card-title">Replace request text?</h3>
        <p id="replace-request-help" className="lab-description">Loading the bundled example will replace the current request text.</p>
        <div className="lab-control-row">
          <button type="button" className="lab-button" onClick={() => replaceDialog.current?.close()}>Keep current text</button>
          <button type="button" className="lab-button lab-button-primary" onClick={() => { replaceDialog.current?.close(); loadSample() }}>Replace with sample</button>
        </div>
      </dialog>
    </PrismCard>
    <PrismCard className="lab-output-card">
      <PrismCardHeader><PrismCardTitle>Prediction</PrismCardTitle></PrismCardHeader>
      <PrismCardContent>
        <div aria-live="polite">
          {result ? <PredictionPanel prediction={result.prediction} previous={previous} /> : <div className="lab-empty">
            <div className="lab-empty-icon"><FlaskConical aria-hidden="true" /></div>
            <strong>{work === 'analyzing' ? 'Analyzing request' : status ? 'Analysis outcome pending' : 'No request analyzed yet'}</strong>
            {!work && !status && <span>The prediction will appear here after analysis.</span>}
          </div>}
        </div>
      </PrismCardContent>
    </PrismCard>
  </div>
}
