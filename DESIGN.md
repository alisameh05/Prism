---
version: alpha
name: Prism
description: "Prism is an AI-powered web attack detection and classification platform. A graphite interface, precise typography, and a cyan-led spectrum support traffic analysis and model evaluation."
colors:
  primary: "#28D9F2"
  secondary: "#93C5FD"
  tertiary: "#C4B5FD"
  spectrum-teal: "#00A9BC"
  spectrum-mint: "#6EE7B7"
  spectrum-pink: "#F472B6"
  spectrum-magenta: "#F44AF5"
  spectrum-halo: "rgba(40, 217, 242, 0.09)"
  canvas: "#08090A"
  canvas-deep: "#010102"
  surface: "#1C1C1F"
  surface-raised: "#232326"
  surface-high: "#28282C"
  surface-panel: "#0F1011"
  surface-tint: "#141516"
  overlay-soft: "rgba(255, 255, 255, 0.05)"
  header-veil: "rgba(11, 11, 11, 0.8)"
  inverse: "#FFFFFF"
  ink: "#F7F8F8"
  body: "#D0D6E0"
  muted: "#8A8F98"
  muted-on-overlay: "#9EA4AE"
  quiet: "#62666D"
  hairline: "#23252A"
  hairline-strong: "#34343A"
  hairline-bright: "#3E3E44"
  hairline-veil: "rgba(255, 255, 255, 0.08)"
  control-border: "#7C818A"
  action:
    on-brand: "#08090A"
    brand-hover: "#53E2F6"
    brand-pressed: "#00A9BC"
    inverse-hover: "#E9EDF1"
    inverse-pressed: "#D0D6E0"
    disabled-fg: "#767B84"
  accent:
    surface: "#10292D"
    hover: "#15363B"
    pressed: "#194247"
    edge: "#45949D"
    blue-surface: "#18283B"
    violet-surface: "#29223B"
  focus:
    ring: "#28D9F2"
    offset: "#08090A"
  selection:
    surface: "#153B42"
    marker: "#28D9F2"
    foreground: "#F7F8F8"
  status:
    legitimate: "#8BC99A"
    legitimate-bg: "#172820"
    malicious: "#FF8991"
    malicious-bg: "#361E25"
    warning: "#EBC678"
    warning-bg: "#302818"
    information: "#A5B9D1"
    information-bg: "#202A37"
    error: "#FF9985"
    error-bg: "#2D1C1B"
    success: "#72DB9E"
    success-bg: "#152B23"
    processing: "#B6BEC9"
    processing-bg: "#242A33"
    unknown: "#A0A4AD"
    unknown-bg: "#26282E"
  chart:
    total: "#D0D6E0"
    axis: "#7C818A"
    category-1: "#93C5FD"
    category-2: "#00A9BC"
    category-3: "#C4B5FD"
    category-4: "#F472B6"
    category-5: "#D0D6E0"
    other: "#A0A4AD"
    logistic-regression: "#93C5FD"
    decision-tree: "#00A9BC"
    artificial-neural-network: "#F472B6"
    baseline: "#8A8F98"
    matrix-0: "#141516"
    matrix-1: "#193043"
    matrix-2: "#26516A"
    matrix-3: "#4482A1"
    matrix-4: "#93C5FD"
typography:
  display-xl:
    fontFamily: "Inter Variable, SF Pro Display, sans-serif"
    fontSize: 56px
    fontWeight: 590
    lineHeight: 1.06
    letterSpacing: -0.022em
  display-lg:
    fontFamily: "Inter Variable, SF Pro Display, sans-serif"
    fontSize: 48px
    fontWeight: 590
    lineHeight: 1.08
    letterSpacing: -0.022em
  display-md:
    fontFamily: "Inter Variable, SF Pro Display, sans-serif"
    fontSize: 40px
    fontWeight: 590
    lineHeight: 1.1
    letterSpacing: -0.022em
  display-sm:
    fontFamily: "Inter Variable, SF Pro Display, sans-serif"
    fontSize: 32px
    fontWeight: 590
    lineHeight: 1.12
    letterSpacing: -0.022em
  serif-accent:
    fontFamily: "Tiempos Headline, ui-serif, Georgia, serif"
    fontSize: 48px
    fontWeight: 400
    lineHeight: 1.1
    letterSpacing: -0.01em
  title-lg:
    fontFamily: "Inter Variable, SF Pro Display, sans-serif"
    fontSize: 24px
    fontWeight: 590
    lineHeight: 1.25
    letterSpacing: -0.012em
  title-md:
    fontFamily: "Inter Variable, SF Pro Display, sans-serif"
    fontSize: 20px
    fontWeight: 510
    lineHeight: 1.3
    letterSpacing: -0.012em
  title-sm:
    fontFamily: "Inter Variable, SF Pro Display, sans-serif"
    fontSize: 17px
    fontWeight: 510
    lineHeight: 1.4
    letterSpacing: -0.012em
  body-lg:
    fontFamily: "Inter Variable, SF Pro Display, sans-serif"
    fontSize: 18px
    fontWeight: 400
    lineHeight: 1.55
    letterSpacing: 0
  body-md:
    fontFamily: "Inter Variable, SF Pro Display, sans-serif"
    fontSize: 15px
    fontWeight: 400
    lineHeight: 1.6
    letterSpacing: 0
  body-sm:
    fontFamily: "Inter Variable, SF Pro Display, sans-serif"
    fontSize: 13px
    fontWeight: 400
    lineHeight: 1.5
    letterSpacing: 0
  caption:
    fontFamily: "Inter Variable, SF Pro Display, sans-serif"
    fontSize: 12px
    fontWeight: 510
    lineHeight: 1.4
    letterSpacing: 0
  micro:
    fontFamily: "Inter Variable, SF Pro Display, sans-serif"
    fontSize: 11px
    fontWeight: 510
    lineHeight: 1.35
    letterSpacing: 0
  code:
    fontFamily: "Berkeley Mono, ui-monospace, SF Mono, Menlo, monospace"
    fontSize: 13px
    fontWeight: 400
    lineHeight: 1.5
    letterSpacing: 0
  button:
    fontFamily: "Inter Variable, SF Pro Display, sans-serif"
    fontSize: 15px
    fontWeight: 510
    lineHeight: 1
    letterSpacing: 0
  nav-link:
    fontFamily: "Inter Variable, SF Pro Display, sans-serif"
    fontSize: 14px
    fontWeight: 510
    lineHeight: 1.4
    letterSpacing: 0
rounded:
  xs: 4px
  sm: 6px
  md: 8px
  lg: 12px
  xl: 16px
  xxl: 24px
  pill: 9999px
  full: 9999px
spacing:
  xs: 8px
  sm: 12px
  md: 16px
  lg: 24px
  xl: 32px
  xxl: 48px
  section: 96px
  section-lg: 160px
motion:
  processing:
    duration: 1200ms
    timingFunction: linear
components:
  button-primary:
    backgroundColor: "{colors.inverse}"
    textColor: "{colors.canvas}"
    typography: "{typography.button}"
    rounded: "{rounded.md}"
    padding: 0 16px
    height: 36px
  button-secondary:
    borderColor: "{colors.hairline-veil}"
    backgroundColor: "{colors.overlay-soft}"
    textColor: "{colors.ink}"
    typography: "{typography.button}"
    rounded: "{rounded.md}"
    padding: 0 16px
    height: 36px
  button-brand:
    backgroundColor: "{colors.primary}"
    textColor: "{colors.action.on-brand}"
    typography: "{typography.button}"
    rounded: "{rounded.md}"
    padding: 0 16px
    height: 36px
  text-link:
    backgroundColor: transparent
    textColor: "{colors.primary}"
    typography: "{typography.body-md}"
  top-nav:
    backgroundColor: "{colors.header-veil}"
    textColor: "{colors.ink}"
    typography: "{typography.nav-link}"
    height: 64px
  hero-band:
    backgroundColor: "{colors.canvas-deep}"
    textColor: "{colors.ink}"
    typography: "{typography.display-xl}"
    padding: 160px
  section-band:
    backgroundColor: "{colors.canvas}"
    textColor: "{colors.body}"
    padding: 96px
  eyebrow-label:
    backgroundColor: transparent
    textColor: "{colors.muted}"
    typography: "{typography.caption}"
  product-frame:
    borderColor: "{colors.hairline}"
    backgroundColor: "{colors.surface-panel}"
    rounded: "{rounded.xl}"
  feature-card:
    backgroundColor: "{colors.surface-tint}"
    textColor: "{colors.ink}"
    typography: "{typography.title-md}"
    rounded: "{rounded.lg}"
    padding: 24px
  feature-card-glass:
    borderColor: "{colors.hairline-veil}"
    backgroundColor: "{colors.overlay-soft}"
    textColor: "{colors.ink}"
    rounded: "{rounded.lg}"
    padding: 24px
  badge-pill:
    backgroundColor: "{colors.accent.surface}"
    textColor: "{colors.primary}"
    typography: "{typography.caption}"
    rounded: "{rounded.pill}"
    padding: 2px 10px
  keyboard-key:
    borderColor: "{colors.hairline-bright}"
    backgroundColor: "{colors.surface-raised}"
    textColor: "{colors.body}"
    typography: "{typography.code}"
    rounded: "{rounded.xs}"
    padding: 2px 6px
  text-input:
    borderColor: "{colors.control-border}"
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    typography: "{typography.body-md}"
    rounded: "{rounded.md}"
    padding: 8px 12px
    height: 36px
  testimonial-card:
    backgroundColor: "{colors.surface-tint}"
    textColor: "{colors.body}"
    typography: "{typography.body-md}"
    rounded: "{rounded.lg}"
    padding: 24px
  code-block:
    backgroundColor: "{colors.surface-panel}"
    textColor: "{colors.body}"
    typography: "{typography.code}"
    rounded: "{rounded.lg}"
    padding: 24px
  footer:
    backgroundColor: "{colors.canvas-deep}"
    textColor: "{colors.muted}"
    typography: "{typography.body-sm}"
    padding: 64px
  selection:
    backgroundColor: "{colors.selection.surface}"
    textColor: "{colors.selection.foreground}"
    markerColor: "{colors.selection.marker}"
  status-label:
    typography: "{typography.caption}"
    rounded: "{rounded.sm}"
    padding: 2px 8px
  chart-panel:
    backgroundColor: "{colors.surface-panel}"
    textColor: "{colors.body}"
    borderColor: "{colors.hairline}"
    typography: "{typography.body-sm}"
    rounded: "{rounded.lg}"
    padding: "{spacing.lg}"
---

# Prism Design System
