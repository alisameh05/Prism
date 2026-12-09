// Prism motion system. CSS mirrors these values as --prism-duration-* and --prism-ease-*.
// Under prefers-reduced-motion, MotionConfig (reducedMotion="user") drops transform motion
// and the global stylesheet collapses CSS transitions, so every state still lands instantly.

export const prismEase = {
  /** Exponential ease-out: everything that arrives or settles. */
  out: [0.16, 1, 0.3, 1],
  /** Symmetric: elements that move between two resting places (collapse, indicator). */
  inOut: [0.65, 0, 0.35, 1],
} as const

export const prismDuration = {
  /** Press feedback. */
  instant: 0.1,
  /** Hover, status cross-fade, small state changes. */
  fast: 0.15,
  /** Selection highlight, tab indicator, sidebar collapse. */
  base: 0.22,
  /** One panel's page entrance. */
  entrance: 0.32,
  /** Gap between consecutive entering panels. */
  stagger: 0.04,
  /** Dispersion rays and chart lines drawing in, numbers counting to their measured value. */
  draw: 0.6,
  /** Theme wipe. */
  theme: 0.45,
  /** How long a newly arrived row keeps its highlight. */
  highlight: 1.2,
} as const

export const prismSpring = {
  /** Selection highlights and indicators that glide between items. */
  glide: { type: 'spring', stiffness: 520, damping: 42, mass: 0.9 },
  /** New rows settling into a list. */
  arrive: { type: 'spring', stiffness: 350, damping: 40 },
} as const

export const prismEntrance = {
  hidden: { opacity: 0, y: 8 },
  visible: { opacity: 1, y: 0 },
} as const
