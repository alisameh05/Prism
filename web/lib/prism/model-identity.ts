import type { ModelId } from '@/lib/prism/model-discovery'

/** Fixed identity for each model family: the same band colour, short code and order everywhere. */
export const modelIdentity: Record<ModelId, { code: string; band: string; series: string }> = {
  logistic_regression: { code: 'LR', band: 'var(--prism-color-model-lr)', series: 'logistic-regression' },
  decision_tree: { code: 'DT', band: 'var(--prism-color-model-dt)', series: 'decision-tree' },
  ann: { code: 'ANN', band: 'var(--prism-color-model-ann)', series: 'artificial-neural-network' },
}
