export const benchmarkModels = [
  { id: 'logistic_regression', name: 'Logistic Regression' },
  { id: 'decision_tree', name: 'Decision Tree' },
  { id: 'ann', name: 'Artificial Neural Network' },
] as const

export type BenchmarkModelId = (typeof benchmarkModels)[number]['id']
export type EvidenceState = 'ready' | 'partial' | 'empty' | 'error' | 'unavailable'

export type BenchmarkSnapshot = {
  provenance: 'development-mock'
  state: EvidenceState
  stateReason: string
  dataset: { name: string | null; revision: string | null; cleaning: string | null; groupSummary: string | null }
  bundle: { id: string | null; featureSchema: string | null; labelSchema: string | null }
  split: { validationId: string | null; validationCount: number | null; testId: string | null; testCount: number | null; seed: number | null }
  protocol: { summary: string | null; hardware: string | null; software: string | null; trainingCohort: number | null }
  models: Record<BenchmarkModelId, { revision: string | null; source: 'trained' | 'mock' | null; validation: null | { macroF1: number; falsePositiveRate: number | null; attackRecall: number | null; inferenceLatencyMs: number | null }; test: null | { accuracy: number; precision: number; recall: number; f1: number; macroF1: number; weightedF1: number; falsePositiveRate: number | null; falseNegativeRate: number | null }; performance: null | { trainingSeconds: number; inferenceLatencyMs: number; throughputRps: number; modelSizeBytes: number; peakMemoryBytes: number | null }; classes: Array<{ name: string; support: number; precision: number | null; recall: number | null; f1: number | null; confusion: number[] }> }>
  experiments: Array<{ id: string; modelId: BenchmarkModelId | 'shared'; title: string; changed: string; split: string | null; state: 'available' | 'unavailable'; note: string }>
  files: Array<{ id: string; label: string; kind: 'notebook' | 'script' | 'results' | 'instructions'; state: 'available' | 'unavailable'; location: string | null }>
}

/**
 * Replace this fixture adapter after D7 publishes the evidence index and exact benchmark schemas.
 * The fixture intentionally carries provenance and unavailable evidence, never fabricated scores.
 */
export async function getBenchmarkSnapshot(): Promise<BenchmarkSnapshot> {
  const emptyModel = { revision: null, source: null, validation: null, test: null, performance: null, classes: [] }
  return {
    provenance: 'development-mock',
    state: 'unavailable',
    stateReason: 'No installed evidence index is connected. Comparison metrics, verified classes, experiment outputs, and local files are not available in this frontend build.',
    dataset: { name: 'WAMM · required source', revision: null, cleaning: null, groupSummary: null },
    bundle: { id: null, featureSchema: null, labelSchema: null },
    split: { validationId: null, validationCount: null, testId: null, testCount: null, seed: null },
    protocol: { summary: null, hardware: null, software: null, trainingCohort: null },
    models: {
      logistic_regression: { ...emptyModel },
      decision_tree: { ...emptyModel },
      ann: { ...emptyModel },
    },
    experiments: [
      { id: 'lr-math', modelId: 'logistic_regression', title: 'Cross-entropy, gradients & L2', changed: 'Regularization and gradient updates', split: null, state: 'unavailable', note: 'Runnable derivation and measured outcomes have not been indexed.' },
      { id: 'tree-math', modelId: 'decision_tree', title: 'Entropy, information gain & complexity', changed: 'Tree depth and split criteria', split: null, state: 'unavailable', note: 'Tree evidence and measured performance have not been indexed.' },
      { id: 'ann-math', modelId: 'ann', title: 'Forward pass, backpropagation & convergence', changed: 'Gradient descent vs. Adam; regularization', split: null, state: 'unavailable', note: 'Loss curves and optimizer experiments have not been indexed.' },
      { id: 'shared-data', modelId: 'shared', title: 'Dataset, labels & split provenance', changed: 'Cleaning and duplicate-grouping procedure', split: null, state: 'unavailable', note: 'Dataset preparation summary and frozen split manifest are not installed.' },
    ],
    files: [
      { id: 'run-instructions', label: 'Experiment run instructions', kind: 'instructions', state: 'unavailable', location: null },
      { id: 'experiment-notebooks', label: 'Runnable notebooks and scripts', kind: 'notebook', state: 'unavailable', location: null },
      { id: 'exported-results', label: 'Exported benchmark and experiment results', kind: 'results', state: 'unavailable', location: null },
    ],
  }
}
