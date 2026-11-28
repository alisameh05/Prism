export type LabPrediction = {
  classification: 'Legitimate' | 'Malicious'
  confidence: number
  provenance: 'mock'
}

export type CsvRow = {
  id: number
  request: string
  reference?: 'Legitimate' | 'Malicious'
  invalidLabel: boolean
}

export interface TestingLabDataService {
  predict(request: string): LabPrediction
}

const demoService: TestingLabDataService = {
  predict(request) {
    const suspiciousFixture = /%2e|\.\.%2f|passwd|<script|union\s+select/i.test(request)
    return {
      classification: suspiciousFixture ? 'Malicious' : 'Legitimate',
      confidence: suspiciousFixture ? 0.91 : 0.88,
      provenance: 'mock',
    }
  },
}

// Replace this service with the versioned API adapter once the backend contracts are approved.
export const mockTestingService = demoService
