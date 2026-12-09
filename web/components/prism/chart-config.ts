import type { CSSProperties } from 'react'

export const prismChartColors = {
  total: 'var(--prism-color-chart-total)',
  axis: 'var(--prism-color-chart-axis)',
  category1: 'var(--prism-color-chart-category-1)',
  category2: 'var(--prism-color-chart-category-2)',
  category3: 'var(--prism-color-chart-category-3)',
  category4: 'var(--prism-color-chart-category-4)',
  category5: 'var(--prism-color-chart-category-5)',
  other: 'var(--prism-color-chart-other)',
  logisticRegression: 'var(--prism-color-chart-logistic-regression)',
  decisionTree: 'var(--prism-color-chart-decision-tree)',
  artificialNeuralNetwork: 'var(--prism-color-chart-artificial-neural-network)',
  baseline: 'var(--prism-color-chart-baseline)',
  legitimate: 'var(--prism-color-status-legitimate)',
  malicious: 'var(--prism-color-status-malicious)',
  unknown: 'var(--prism-color-status-unknown)',
} as const

export const prismModelSeries = [
  { id: 'logistic-regression', label: 'Logistic Regression', color: prismChartColors.logisticRegression, strokeDasharray: undefined, marker: 'circle' },
  { id: 'decision-tree', label: 'Decision Tree', color: prismChartColors.decisionTree, strokeDasharray: '8 4', marker: 'square' },
  { id: 'artificial-neural-network', label: 'Artificial Neural Network', color: prismChartColors.artificialNeuralNetwork, strokeDasharray: '8 3 2 3', marker: 'triangle' },
] as const

export const prismChartConfig = {
  'logistic-regression': { label: 'Logistic Regression', color: prismChartColors.logisticRegression },
  'decision-tree': { label: 'Decision Tree', color: prismChartColors.decisionTree },
  'artificial-neural-network': { label: 'Artificial Neural Network', color: prismChartColors.artificialNeuralNetwork },
  legitimate: { label: 'Legitimate', color: prismChartColors.legitimate },
  malicious: { label: 'Malicious', color: prismChartColors.malicious },
  unknown: { label: 'Unknown', color: prismChartColors.unknown },
} satisfies Record<string, { label: string; color: string }>

/**
 * Recharts draw-in settings: series draw once on first render (600ms, ease-out). Recharts 3's
 * default isAnimationActive="auto" already skips animation under prefers-reduced-motion, so the
 * final chart shows immediately there. Never re-trigger on refresh: keep series keys stable.
 */
export const prismChartAnimation = {
  animationBegin: 80,
  animationDuration: 600,
  animationEasing: 'ease-out',
} as const

export const prismChartStyle = {
  '--chart-grid': 'var(--prism-color-hairline)',
  '--chart-axis': prismChartColors.axis,
  '--chart-total': prismChartColors.total,
} as CSSProperties

export function confusionCellStyle(share: number | null): CSSProperties {
  if (share === null || !Number.isFinite(share)) {
    return {
      backgroundColor: 'var(--prism-color-surface-panel)',
      color: 'var(--prism-color-body)',
      backgroundImage: 'repeating-linear-gradient(135deg, transparent 0 5px, var(--prism-color-chart-axis) 5px 6px)',
    }
  }
  const bucket = share <= 0 ? 0 : share <= 0.25 ? 1 : share <= 0.5 ? 2 : share <= 0.75 ? 3 : 4
  return {
    backgroundColor: `var(--prism-color-chart-matrix-${bucket})`,
    color: bucket >= 3 ? 'var(--prism-color-canvas)' : 'var(--prism-color-ink)',
  }
}
