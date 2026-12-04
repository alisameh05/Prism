'use client'

import { useEffect, useRef, useState } from 'react'
import { AlertCircle, Play, Upload } from 'lucide-react'
import { PrismCard, PrismCardContent, PrismCardHeader, PrismCardTitle, PrismTable } from '@/components/prism/shared-ui'
import { StatusIndicator } from '@/components/prism/status-indicator'
import { maxCsvBytes, validateCsv, type BulkValidation } from '@/lib/prism/bulk-validation'

type UploadState =
  | { status: 'empty' }
  | { status: 'validating'; fileName: string }
  | { status: 'failed'; file: File; message: string; serviceUnavailable?: boolean }
  | { status: 'staged'; stage: BulkValidation }

const rejectionReasons = {
  blank_request: 'Blank request',
  request_too_large: 'Request exceeds 65,536 UTF-8 bytes',
}

export function BulkStaging() {
  const [upload, setUpload] = useState<UploadState>({ status: 'empty' })
  const input = useRef<HTMLInputElement>(null)
  const chooseButton = useRef<HTMLButtonElement>(null)
  const errorSummary = useRef<HTMLParagraphElement>(null)
  const validation = useRef<AbortController | null>(null)
  useEffect(() => () => validation.current?.abort(), [])
  useEffect(() => {
    if (upload.status === 'failed') errorSummary.current?.focus()
  }, [upload])

  async function chooseFile(file?: File) {
    if (!file) return
    validation.current?.abort()
    const controller = new AbortController()
    validation.current = controller
    if (file.size > maxCsvBytes) {
      setUpload({ status: 'failed', file, message: 'CSV exceeds the 5 MiB limit.' })
      return
    }

    setUpload({ status: 'validating', fileName: file.name })
    const result = await validateCsv(file, controller.signal)
    if (controller.signal.aborted) return
    setUpload('stage' in result
      ? { status: 'staged', stage: result.stage }
      : { status: 'failed', file, ...result })
  }

  function removeFile() {
    validation.current?.abort()
    setUpload({ status: 'empty' })
    chooseButton.current?.focus()
  }

  const stage = upload.status === 'staged' ? upload.stage : null
  const failure = upload.status === 'failed' ? upload : null
  const selectedName = stage?.file_name ?? failure?.file.name ?? (upload.status === 'validating' ? upload.fileName : null)
  const validating = upload.status === 'validating'
  const uploadDescription = failure ? 'csv-format-help csv-upload-error' : 'csv-format-help'

  return <div className="lab-mode-layout">
    <PrismCard>
      <PrismCardHeader><PrismCardTitle>Upload request dataset</PrismCardTitle></PrismCardHeader>
      <PrismCardContent>
        <input
          ref={input} className="lab-file-input" type="file" accept=".csv,text/csv"
          aria-label="CSV file" aria-describedby={uploadDescription} tabIndex={-1}
          onChange={(event) => { void chooseFile(event.currentTarget.files?.[0]); event.currentTarget.value = '' }}
        />
        <button
          ref={chooseButton} className="lab-dropzone" type="button" aria-describedby={uploadDescription}
          onClick={() => input.current?.click()} onDragOver={(event) => event.preventDefault()}
          onDrop={(event) => { event.preventDefault(); void chooseFile(event.dataTransfer.files[0]) }}
        >
          <span className="lab-upload-icon"><Upload aria-hidden="true" /></span>
          <strong>{selectedName ? 'Choose another CSV' : 'Choose CSV'}</strong>
          <span>Or drop a CSV file here</span>
        </button>
        <div id="csv-format-help" className="lab-format-hint">
          <p>One request column is required. Use <code>Full_HTTP_Request</code>, <code>request</code>, <code>raw_request</code>, or <code>http_request</code>.</p>
          <p>For one optional reference-label column, use <code>Label</code>, <code>reference_label</code>, or <code>class</code>. Headers are case-insensitive. Extra columns are ignored.</p>
          <p>Use UTF-8 with up to 5 MiB per file, 5 MiB plus 64 KiB per multipart upload, 1,000 data records, and 65,536 UTF-8 bytes per request.</p>
          <p>Quote requests that span multiple lines. The header is record 1 and a quoted multiline request counts as one record.</p>
          <pre className="lab-csv-example"><code>{'Full_HTTP_Request,Label\n"GET / HTTP/1.1\nHost: local.test",normal'}</code></pre>
        </div>
        {selectedName && <p className="lab-stage-identity">Selected file <strong>{selectedName}</strong></p>}
        {failure && <p id="csv-upload-error" ref={errorSummary} tabIndex={-1} className="lab-inline-error" role="alert">
          <AlertCircle aria-hidden="true" />
          <span>{failure.serviceUnavailable && <><strong>Local service unavailable.</strong> </>}{failure.message}</span>
        </p>}
        <div className="lab-actions-row">
          {failure?.serviceUnavailable && <button type="button" className="lab-button" onClick={() => {
            chooseButton.current?.focus()
            void chooseFile(failure.file)
          }}>Retry</button>}
          <button type="button" className="lab-button lab-button-quiet" onClick={removeFile} disabled={!selectedName}>Remove file</button>
          <button type="button" className="lab-button lab-button-primary" disabled aria-describedby="bulk-start-status"><Play aria-hidden="true" /> Analyze CSV</button>
        </div>
        <p id="bulk-start-status" className="lab-format-hint">{stage ? 'Batch analysis is unavailable in this dashboard version.' : 'Validate a CSV with at least one usable request to prepare a batch.'}</p>
      </PrismCardContent>
    </PrismCard>
    <PrismCard>
      <PrismCardHeader><PrismCardTitle>Validation preview</PrismCardTitle></PrismCardHeader>
      <PrismCardContent>
        <div className="lab-status-message" role="status">
          {validating ? <StatusIndicator status="processing" label="Validating CSV…" /> : stage ? `CSV staged. ${stage.usable_records} usable of ${stage.data_records} data records. ${stage.rejected_records} rejected.` : 'No CSV staged.'}
        </div>
        <div aria-busy={validating}>
          {stage && <>
            <p className="lab-stage-identity">Stage ID <code>{stage.staging_id}</code></p>
            <div className="lab-label-coverage">
              <h3 className="prism-card-title">Reference labels for usable records</h3>
              <dl className="lab-bulk-metrics">
                <div><dt>Eligible</dt><dd>{stage.label_coverage.eligible_count}</dd></div>
                <div><dt>Missing label</dt><dd>{stage.label_coverage.absent_count}</dd></div>
                <div><dt>Unknown label</dt><dd>{stage.label_coverage.unrecognized_count}</dd></div>
              </dl>
              <p>Usable requests with missing or unknown labels can produce predictions. Evaluation uses eligible labels only.</p>
            </div>
            {stage.rejections.length > 0 && <div className="prism-table-wrap lab-table-wrap">
              <PrismTable className="lab-bulk-table">
                <caption>Rejected CSV records</caption>
                <thead><tr><th scope="col" className="numeric">Record</th><th scope="col">Reason</th></tr></thead>
                <tbody>{stage.rejections.map(({ record_number, reason }) => <tr key={record_number}>
                  <td className="numeric">{record_number}</td><td>{rejectionReasons[reason]}</td>
                </tr>)}</tbody>
              </PrismTable>
            </div>}
          </>}
        </div>
      </PrismCardContent>
    </PrismCard>
  </div>
}
