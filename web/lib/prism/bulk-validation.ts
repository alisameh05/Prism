export const maxCsvBytes = 5 * 1024 * 1024

export type BulkValidation = {
  staging_id: string
  file_name: string
  data_records: number
  usable_records: number
  rejected_records: number
  rejections: {
    record_number: number
    reason: 'blank_request' | 'request_too_large'
  }[]
  label_coverage: {
    eligible_count: number
    absent_count: number
    unrecognized_count: number
  }
}

type CsvValidationResult =
  | { stage: BulkValidation }
  | { message: string; serviceUnavailable?: boolean }

export async function validateCsv(file: File, signal: AbortSignal): Promise<CsvValidationResult> {
  const form = new FormData()
  form.append('file', file)
  const response = await fetch('/api/v1/bulk/validate', { method: 'POST', body: form, signal }).catch(() => null)
  if (!response) return { message: 'Check the local Prism API, then retry.', serviceUnavailable: true }
  const body = await response.json().catch(() => null)
  if (!response.ok) {
    // The API and proxy use a safe error envelope that omits the uploaded content.
    const message = body?.error?.message
    if (typeof message === 'string' && message) {
      return { message, serviceUnavailable: body.error.code === 'BACKEND_UNREACHABLE' }
    }
  }
  if (
    response.ok && typeof body?.staging_id === 'string' && body.staging_id &&
    typeof body.file_name === 'string' && Number.isInteger(body.data_records) &&
    Number.isInteger(body.usable_records) && Number.isInteger(body.rejected_records) &&
    Array.isArray(body.rejections) && body.rejections.every(
      (row: { record_number?: unknown; reason?: unknown } | null) =>
        Number.isInteger(row?.record_number) && (row?.reason === 'blank_request' || row?.reason === 'request_too_large'),
    ) && Number.isInteger(body.label_coverage?.eligible_count) &&
    Number.isInteger(body.label_coverage?.absent_count) && Number.isInteger(body.label_coverage?.unrecognized_count)
  ) return { stage: body }
  return { message: 'CSV validation failed. Choose the file again to retry.', serviceUnavailable: response.status === 502 }
}
