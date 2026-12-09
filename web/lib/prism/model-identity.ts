import type { ModelId } from '@/lib/prism/model-discovery'

/** Fixed identity for each model family: the same band colour, short code and order everywhere. */
export const modelIdentity: Record<ModelId, { code: string; band: string; series: string }> = {
  logistic_regression: { code: 'LR', band: 'var(--prism-color-model-lr)', series: 'logistic-regression' },
  decision_tree: { code: 'DT', band: 'var(--prism-color-model-dt)', series: 'decision-tree' },
  ann: { code: 'ANN', band: 'var(--prism-color-model-ann)', series: 'artificial-neural-network' },
}

/** Short, still-unique display form of a revision; the full value stays in the title and for screen readers. */
export function shortRevision(revision: string) {
  const [scheme, digest] = revision.includes(':') ? revision.split(':', 2) : ['', revision]
  return digest.length > 16 ? `${scheme ? `${scheme}:` : ''}${digest.slice(0, 12)}…` : revision
}
