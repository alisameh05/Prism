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

## Overview

**Prism** is an AI-powered web attack detection and classification platform. Its tagline is **See beyond the request.** A graphite interface and precise Inter hierarchy bring request evidence, detection results, and model performance into a compact workspace. Cyan identifies interaction and identity. Blue and violet support selected research illustrations. The full spectrum appears in a few brand and processing moments.

This root guide governs Prism marketing, application, and research UI. Use it as the design input for v0, Codex, and other development agents. Front matter supplies exact primitive values. The rules below assign those values to components, states, and charts.

## Colors

### Brand & Accent

| Role | Token | Use |
| --- | --- | --- |
| Primary cyan | `{colors.primary}` | Brand mark fallback, links, active indicators, and occasional filled product actions |
| Secondary blue | `{colors.secondary}` | Analysis illustrations and the cool processing gradient endpoint |
| Tertiary violet | `{colors.tertiary}` | Model illustrations and selected research highlights |
| Teal | `{colors.spectrum-teal}` | Pressed brand action and assigned chart series |
| Mint | `{colors.spectrum-mint}` | String syntax in code blocks |
| Pink | `{colors.spectrum-pink}` | Warm gradient stop and assigned chart series |
| Magenta | `{colors.spectrum-magenta}` | Full spectrum endpoint in bounded artwork |

All seven reference hues retain their supplied sRGB values. Prism uses dark accent surfaces and pairs cyan actions with dark text. Apply cyan on `{colors.accent.surface}` to brand badges and compact tinted controls. Match blue to `{colors.accent.blue-surface}` and violet to `{colors.accent.violet-surface}` for compact callouts. Use one decorative accent family per feature panel. Cyan interaction cues can appear wherever controls need them.

### Surface, Text & Borders

| Layer or role | Token | Use |
| --- | --- | --- |
| Deep floor | `{colors.canvas-deep}` | Marketing hero and footer |
| Work area | `{colors.canvas}` | Application and standard marketing bands |
| Panel | `{colors.surface-panel}` | Charts, product captures, and code |
| Card tint | `{colors.surface-tint}` | Low-emphasis cards |
| Surface → raised → high | `{colors.surface}` → `{colors.surface-raised}` → `{colors.surface-high}` | Inputs, menus, keys, and neutral interaction states |
| Overlay and veil | `{colors.overlay-soft}`, `{colors.header-veil}` | Bounded glass treatment and sticky marketing header |
| Ink and body | `{colors.ink}`, `{colors.body}` | Headings and labels, then evidence and running text |
| Secondary text | `{colors.muted}`, `{colors.muted-on-overlay}` | Captions, secondary copy, fine print, and placeholders. Use the latter on glass over a neutral surface |
| Quiet | `{colors.quiet}` | Decorative detail only |
| Hairlines | `{colors.hairline}`, `{colors.hairline-strong}`, `{colors.hairline-bright}`, `{colors.hairline-veil}` | Decorative divisions, graded edges, keyboard chips, and overlay edges |
| Control boundary | `{colors.control-border}` | Inputs, unchecked checkboxes, and other controls whose outline identifies the affordance |

### Interaction, Focus & Selection

| Element | Rest | Hover | Pressed or persistent state |
| --- | --- | --- | --- |
| White primary button | `{colors.inverse}` / `{colors.canvas}` | `{colors.action.inverse-hover}` / same text | `{colors.action.inverse-pressed}` / same text |
| Neutral secondary button | `{colors.overlay-soft}` / `{colors.ink}` | `{colors.surface-high}` / same text | `{colors.surface-raised}` / same text |
| Filled brand button | `{colors.primary}` / `{colors.action.on-brand}` | `{colors.action.brand-hover}` / same text | `{colors.action.brand-pressed}` / same text |
| Inline text link | `{colors.primary}`, underlined | `{colors.action.brand-hover}`, underlined | `{colors.primary}`, thicker underline |
| Small tinted control | `{colors.accent.surface}` / `{colors.primary}` | `{colors.accent.hover}` / same text | `{colors.accent.pressed}` / same text |
| Navigation item, tab, or row | `{colors.ink}` on its normal surface | `{colors.surface-high}` / `{colors.ink}` | `{colors.selection.surface}` / `{colors.selection.foreground}`, with a 2px `{colors.selection.marker}` indicator |
| Input | `{colors.surface}` / `{colors.ink}`, with `{colors.control-border}` | Same, with `{colors.muted-on-overlay}` boundary | Shared keyboard focus. Invalid inputs use the error foreground for the boundary and display an adjacent error message |

Foreground follows the slash in color pairs. Use a bottom rule for selected tabs, a leading rule for the current navigation item, and a leading rule plus a checked checkbox for selected rows. Expose selection through the native control or the matching `aria-selected`, `aria-current`, or `aria-pressed` state. For highlighted text, use the selection surface and foreground. Use `{colors.accent.edge}` when a tinted control needs a visible outline.

Draw a 2px `{colors.focus.ring}` on `:focus-visible` with a 2px `{colors.focus.offset}` separator, following the control radius. Keep the outline clear of clipping containers and sticky chrome. In forced-colors mode, use the system focus outline and retain borders, underlines, checks, and state labels. Disabled controls use `{colors.surface}` and `{colors.action.disabled-fg}` with native disabled behavior where available. Use regular readable text to explain why an action is unavailable.

### Semantic

Use the matching foreground for both icon and label on the paired background. Classifications describe a request. Warnings and information describe context. Errors and success describe application outcomes. Processing describes active work.

| Role | Foreground | Background | Visible label and icon |
| --- | --- | --- | --- |
| Normal or legitimate request | `{colors.status.legitimate}` | `{colors.status.legitimate-bg}` | Legitimate · shield check |
| Malicious request | `{colors.status.malicious}` | `{colors.status.malicious-bg}` | Malicious · shield alert |
| Warning | `{colors.status.warning}` | `{colors.status.warning-bg}` | Warning · triangle alert |
| Information | `{colors.status.information}` | `{colors.status.information-bg}` | Info · circled information |
| Application error | `{colors.status.error}` | `{colors.status.error-bg}` | Error · circled X |
| Application success | `{colors.status.success}` | `{colors.status.success-bg}` | Success · circled check |
| Loading or processing | `{colors.status.processing}` | `{colors.status.processing-bg}` | Loading or Processing · segmented ring |
| Unknown or unclassified result | `{colors.status.unknown}` | `{colors.status.unknown-bg}` | Unclassified · circled question mark |

Give the label a 16px icon and an 8px gap. Show “Queued” with the processing pair if a job is waiting. A completed run without a classification shows “Unclassified” and includes a reason when available. Use a polite live status for processing and completion and an alert for an error requiring immediate attention. Announce meaningful changes once per operation and mark the affected region busy while it updates. Give determinate progress an accessible value and maximum. Label response code, severity, predicted class, and confidence independently.

### Contrast

Use at least 4.5:1 for normal text, 3:1 for WCAG large text, and 3:1 for controls, focus cues, and graphical marks needed to understand the UI. Display ratios are rounded. [WCAG text contrast](https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html) · [WCAG non-text contrast](https://www.w3.org/WAI/WCAG22/Understanding/non-text-contrast.html) · [WCAG use of color](https://www.w3.org/WAI/WCAG22/Understanding/use-of-color.html)

| Foreground on background | Contrast |
| --- | --- |
| Ink / body / muted on canvas | 18.73 / 13.64 / 6.13 |
| Muted on high surface | 4.52 |
| Muted-on-overlay on overlay composited over high surface | 5.04 |
| Canvas on inverse button, rest / hover / pressed | 19.93 / 16.94 / 13.64 |
| On-brand on cyan button, rest / hover / pressed | 11.67 / 12.88 / 7.02 |
| Cyan on accent surface, rest / hover / pressed | 8.93 / 7.58 / 6.43 |
| Blue on its tint / violet on its tint | 8.29 / 8.21 |
| Selection marker on selection surface | 7.08 |
| Control border on overlay composited over high surface | 3.23 |
| Focus ring on overlay composited over high surface / on dark separator | 7.40 / 11.67 |
| Lowest status label contrast on its own tint | 5.90 |

Limit the soft overlay to one layer over a standard neutral surface. Add an opaque panel behind text or controls over images or brighter surfaces. Subtle hairlines and quiet elements serve decorative roles. Use muted text or the control boundary wherever a distinction carries meaning. The dark focus separator keeps the cyan outline legible around bright and selected controls.

## Typography

### Font Family & Hierarchy

Use Inter Variable with `cv01` and `ss03`. Use 510, 590, and 680 for medium, semibold, and strong emphasis. The front matter specifies sizes, line heights, tracking, and stacks. If only static Inter is available, use 500, 600, and 700 for those three weights. Use tabular numbers in data tables and metrics.

| Tier | Token | Size / weight / line height | Use |
| --- | --- | --- | --- |
| Display | `{typography.display-xl}` | 56px / 590 / 1.06 | Marketing hero |
| Display | `{typography.display-lg}` | 48px / 590 / 1.08 | Main marketing section |
| Display | `{typography.display-md}` | 40px / 590 / 1.1 | Marketing subsection |
| Display | `{typography.display-sm}` | 32px / 590 / 1.12 | Feature band |
| Editorial | `{typography.serif-accent}` | 48px / 400 / 1.1 | Rare editorial accent |
| Titles | `{typography.title-lg}`, `{typography.title-md}`, `{typography.title-sm}` | 24px / 590 / 1.25, 20px / 510 / 1.3, 17px / 510 / 1.4 | App page, section or card, and compact list heading |
| Body | `{typography.body-lg}`, `{typography.body-md}`, `{typography.body-sm}` | 18px / 400 / 1.55, 15px / 400 / 1.6, 13px / 400 / 1.5 | Hero lead, running text, and supporting details |
| Labels | `{typography.caption}`, `{typography.micro}` | 12px / 510 / 1.4, 11px / 510 / 1.35 | Labels and badges, then tertiary metadata |
| Code | `{typography.code}` | 13px / 400 / 1.5 | Evidence snippets, code, and shortcuts |
| Controls | `{typography.button}`, `{typography.nav-link}` | 15px / 510 / 1, 14px / 510 / 1.4 | Buttons and navigation |

Use tone and weight to establish hierarchy in dense panels. Keep −0.022em tracking for display and −0.012em for titles. Use licensed Tiempos Headline for the editorial accent where available, otherwise use Source Serif 4, then Georgia. For code and shortcut glyphs, use licensed Berkeley Mono where available, otherwise use JetBrains Mono, then IBM Plex Mono.

## Layout

### Spacing System

Keep the 4px baseline and 8px control rhythm. The scale is 8, 12, 16, 24, 32, and 48px with 96 and 160px marketing band tokens. Use 24px card padding and 8–12px gaps inside compact components. Use 24px application section gaps and 16px grid gutters. Dense desktop table rows use 36px minimum height with 8px block and 12px inline cell padding, growing to fit the content.

### Grid & Container

- Center marketing content in a 1024–1200px measure and cap hero copy near 640px. Use a headline, lead, and action pair followed by a wide Prism product capture. Use two or three feature columns with mixed widths where the content warrants it.
- Align dashboard panels to a common grid. Use two desktop columns for comparable panels. Give traffic tables, detailed timelines, and model comparisons the full available width when needed. Align page titles, filters, and active context with the data they govern.
- Use larger band spaces for editorial context. Group related controls and evidence tightly so users can scan repeated values. Keep actions near the rows or panels they affect.

## Elevation & Depth

| Level | Treatment |
| --- | --- |
| Floor | `{colors.canvas-deep}` or `{colors.canvas}` |
| Card | `{colors.surface-tint}` and a neutral hairline where a boundary helps |
| Technical panel | `{colors.surface-panel}` with a 1px `{colors.hairline}` |
| Glass | `{colors.overlay-soft}` and a 1px `{colors.hairline-veil}`, on a single feature frame |
| Raised | `{colors.surface}` through `{colors.surface-high}` for menus, controls, and keys |
| Veil | `{colors.header-veil}` with 12px backdrop blur and a bottom hairline for the sticky marketing header |

Use the surface ramp and hairlines for elevation. Keep routine component shadows at zero. A hero product frame may use one subtle cyan halo. A decorative diagram connector may taper to transparent. Keep logical diagram edges solid and labeled.

### Spectral Gradients

These image tokens use the bounds of the mark or illustration. Resolve color references from front matter. Stops interpolate in sRGB. Use the fallback where gradient rendering is unavailable or the mark needs a single color.

| Token | Exact definition | Fallback | Scope |
| --- | --- | --- | --- |
| `gradient.spectrum` | `linear-gradient(112deg in srgb, {colors.primary} 0%, {colors.secondary} 25%, {colors.tertiary} 50%, {colors.spectrum-pink} 76%, {colors.spectrum-magenta} 100%)` | `{colors.primary}` | Original Prism mark at display scale or one focal refraction illustration |
| `gradient.analysis` | `linear-gradient(112deg in srgb, {colors.primary} 0%, {colors.secondary} 55%, {colors.tertiary} 100%)` | `{colors.secondary}` | Decorative model diagram plane or ray, or one 2px edge on a selected editorial feature |
| `gradient.processing` | `linear-gradient(90deg in srgb, {colors.primary} 0%, {colors.secondary} 100%)` | `{colors.status.processing}` | A 2px indicator stroke or track segment for a labeled AI task |
| `gradient.halo` | `radial-gradient(ellipse at 50% 0% in srgb, {colors.spectrum-halo} 0%, transparent 70%)` | transparent | Optional ambient backing for a single hero frame |

Use the full spectrum once per viewport. Use a solid cyan mark in compact app chrome and an ink wordmark at all sizes. Keep buttons, quantitative chart marks, headings, rows, cards, page backgrounds, and navigation surfaces solid. For an indeterminate task, animate only the clipped processing stroke or segment at the documented motion token. Under reduced motion, show the solid processing fallback and its text label. Determinate progress changes length with the reported value.

## Shapes

| Radius | Value | Use |
| --- | --- | --- |
| `{rounded.xs}` | 4px | Shortcut keys and tiny chips |
| `{rounded.sm}` | 6px | Small controls, inline tags, and status labels |
| `{rounded.md}` | 8px | Buttons and inputs |
| `{rounded.lg}` | 12px | Cards, charts, and code |
| `{rounded.xl}` | 16px | Framed product captures |
| `{rounded.xxl}` | 24px | Oversized feature tiles |
| `{rounded.pill}` | 9999px | Small brand or release badges |
| `{rounded.full}` | 9999px | Equal-width-and-height avatars |

## Components

### Navigation

- **Top nav.** Use a 64px sticky marketing bar with a translucent veil, blur, and bottom hairline. Place the Prism identity left, primary marketing links centrally, and the account link and white CTA at the right where relevant. Render app navigation on a solid neutral surface. Use the shared current-item indicator and programmatic state.
- **Mobile menu.** Open a full-screen dark sheet from the sticky menu button. Move focus inside on open and restore it to the trigger on close. Retain desktop menu order and current-location indication.

### Buttons & Links

- **Primary.** Use white for the dominant action with 36px desktop height, 16px inline padding, and an 8px radius. Use one or two per marketing band and one per app action group.
- **Secondary.** Use the same geometry with a soft overlay, subtle edge, and ink label. Use the dedicated control boundary wherever the outline identifies the affordance.
- **Brand.** Use filled cyan sparingly for an explicit Prism product action, such as starting classification. Use the same anatomy as the white primary, which remains the default.
- **Text link.** Underline inline links. Standalone navigation links may omit the underline at rest when placement and grouping identify them as controls. All links use the shared keyboard focus treatment.

### Bands & Content

- **Hero and section bands.** Use the deep floor for the hero with a display headline, 18px lead, and compact action pair. Use the standard canvas for later bands with an eyebrow where it adds context, a heading, body copy, and a feature grid. Add one focal illustration where it explains the feature.
- **Product frame.** Use a real Prism capture or mock-data view in the 16px frame and 1px border. Use a plain frame in the app. The single marketing hero frame can use the halo.
- **Feature and testimonial cards.** Use 12px corners and 24px padding. Default to the tinted surface and reserve glass for a bounded editorial tile. Feature headings use title-md with muted support text, upgraded on overlays. Testimonials use body-md, muted attribution, and an optional organization mark.
- **Badges and statuses.** Use the cyan badge for releases and features. Use the named semantic label and icon for request verdicts and application status, including inside a selected row. Spell out what a status count measures.
- **Shortcut keys.** Use a compact mono chip on the raised surface with a brighter top hairline. Associate the shortcut with its action and display the platform modifier where known.

### Forms, Tables & Code

- **Text input.** Use the neutral fill, 8px radius, measured control boundary, ink value, visible label, and readable placeholder. Apply focus and invalid treatments independently so both remain visible. Associate the help or error copy with the field.
- **Tables.** Use neutral hairline row separators. Mark selection with a check and the selected-row treatment. Use a visible sort arrow and programmatic sort state. Right-align numeric columns, give units explicitly, and provide access to the full value when a dense cell truncates content.
- **Code and request evidence.** Use the panel color, 12px radius, 24px padding, and 13px mono. Use secondary blue for keys, violet for keywords, mint for strings, and body for punctuation and plain text. Contain horizontal scrolling within the block. Keep labels in neutral text.

### Footer

Use the deep floor, muted 13px links, 64px padding, and five to six columns for a full marketing link inventory. Set legal copy and fine print in readable muted text. If service status is shown, use the matching semantic label and icon, for example “Operational” with a circled check.

### Data Visualization

Use a neutral plot panel, decorative gridlines in `{colors.hairline}`, necessary axes and reference outlines in `{colors.chart.axis}`, and body-sm labels. Use 2px data strokes and 6px markers where shown. State units in the axis label or subtitle. Use common legend order, formatting, time zone, and bin size for comparable data. Supply a concise summary and an accessible data table. Use shapes, dash patterns, patterns in bar fills, or direct labels to carry meaning in monochrome. Give adjacent stacked segments a panel-color separator where needed. Provide exact values without requiring pointer hover.

| Model | Color token | Standard comparison series | Marker |
| --- | --- | --- | --- |
| Logistic Regression | `{colors.chart.logistic-regression}` | Solid | Circle |
| Decision Tree | `{colors.chart.decision-tree}` | Dash 8/4 | Square |
| Artificial Neural Network | `{colors.chart.artificial-neural-network}` | Dash-dot 8/3/2/3 | Triangle |

Keep these assignments and order in charts, table keys, tooltips, and exports. Highlight a series with a 3px stroke and an end label. Show legend selection with a check or control state and keep the original series hue. Chart titles and visible labels identify whether a hue encodes a model, category, or another dimension.

| View | Default visual encoding |
| --- | --- |
| HTTP traffic | Total requests use the neutral total line. Classified traffic uses legitimate, malicious, and unknown semantic foregrounds with solid circle, dashed triangle, and dotted square respectively. In stacked counts use that bottom-to-top order and solid, diagonal-hatched, and dotted fills. Label volume and verdict counts explicitly. |
| Attack category distribution | Use horizontal count bars with direct category names and values. Initialize slots category-1 through category-5 by canonical category ID order and persist the ID-to-slot mapping. Allocate only unused slots to new IDs. Keep assignments across filters, time ranges, and taxonomy revisions. Rank displayed bars by count with ID as tie-breaker. Use named neutral bars or small multiples for categories without a slot. Use the other token for an explicitly aggregated “Other” bucket with its constituents available. |
| Threat timeline | Use the traffic classification markers. Warnings use a labeled diamond and the warning foreground. Show timestamps. When events overlap, stack them into a count with an accessible detail list. Use the same category assignments for a category view. |
| Model comparison | Use the fixed series for ROC and precision–recall. Use grouped horizontal bars with value and model labels for scalar rankings. Use the neutral baseline with a dotted stroke and text label for reference or chance curves. |
| Training and validation loss | Default to one panel per model. Keep the model hue and marker shape. Training uses solid with filled markers. Validation uses dash 6/4 with hollow markers. Label both series. Share limits across comparable loss functions and datasets. Preserve reported values with linear segments and show gaps for missing observations. |
| Confusion matrix | Put actual classes in rows and predicted classes in columns. Default to row-normalized fills and display counts and row percentages. Use the fixed buckets below. Provide labeled false-positive and false-negative summaries where applicable. |
| Mathematical experiments | Use the neutral baseline with a dotted stroke and text label. Use the fixed model key for models and category slots in stable series-ID order for other conditions. Show parameter, units, and sample size when available. Draw labeled interval bounds with dashed lines and optional same-hue fill at 12% opacity. |
| Classification metrics | Use fixed model colors for model comparisons of accuracy, precision, recall, and F1. Label metrics and use a consistent 0–1 or 0–100% scale within a view. Name macro, micro, and weighted averages explicitly. Add per-class support where available and display “N/A” for unavailable metrics. |

For the matrix, calculate the bucket from the exact cell count divided by the actual-class row total. A count-only view can retain normalized fills with the scale labeled. A missing value or zero-total row uses `{colors.surface-panel}`, neutral hatching in `{colors.chart.axis}`, and a visible “N/A” label in `{colors.body}`. A zero cell in a nonempty row uses the zero bucket.

| Exact cell share | Background | Label foreground | Contrast |
| --- | --- | --- | --- |
| 0% | `{colors.chart.matrix-0}` | `{colors.ink}` | 17.18 |
| >0% to 25% | `{colors.chart.matrix-1}` | `{colors.ink}` | 12.77 |
| >25% to 50% | `{colors.chart.matrix-2}` | `{colors.ink}` | 8.00 |
| >50% to 75% | `{colors.chart.matrix-3}` | `{colors.canvas}` | 4.70 |
| >75% to 100% | `{colors.chart.matrix-4}` | `{colors.canvas}` | 11.05 |

## Do's and Don'ts

- Lead with evidence, controls, and values. Keep card density and typography consistent across marketing examples and the application.
- Emphasize important content through hierarchy, position, a labeled state, or a brighter neutral edge. Use spectral treatments within their defined bounds.
- Use solid fills and 8px corners for ordinary buttons, pill corners for small brand badges, and neutral surfaces for repeated app chrome.
- Keep elevation flat and ornament sparse. Avoid stacked translucency, heavy shadows, neon effects, and unnecessary motion.
- Refer to role tokens in components. Keep verdict colors, model identity, and brand accents tied to their assigned meanings.

## Responsive Behavior

| Width | Marketing behavior | Application behavior |
| --- | --- | --- |
| <640px | Menu button replaces horizontal links, display-xl falls to 36–40px, feature grids stack, and product captures can bleed to the viewport edge | Stack overview panels, wrap filters, and allow wide evidence to scroll inside its panel |
| 640px to <1024px | Two-up feature grid, core links where they fit, and band spacing of 64–96px | Use two compact panels when both stay readable. Give wide tables and plots their own row |
| 1024px to 1440px | Two- and three-up feature grids with 96–160px band spacing | Align comparison panels in two columns and use full-width detail tables |
| >1440px | Cap marketing content near 1200px with full-bleed dark canvas | Keep the workstation grid and let dense tables use the available content width |

### Touch Targets, Collapsing & Images

Provide at least 44×44px hit areas on touch while keeping the specified visual density on desktop. Separate neighboring targets and make each action available without a shortcut. Keep the marketing header sticky at all widths. Preserve type sizes in cards and preserve the aspect ratio of product captures. Crop peripheral capture content first. Drop decorative halo and connector effects when space is tight. Keep data and labels available when plots simplify, and support keyboard interaction when tables scroll.

## Iteration Guide

1. Identify the component and its state, then resolve colors and dimensions from the corresponding tokens.
2. Check default, hover, pressed, focus, selected, disabled, invalid, and reduced-motion states where they apply. Check the neutral and tinted surfaces behind the element.
3. Resolve chart roles by stable series ID. Verify that meaning survives in grayscale, keyboard interaction, the companion table, and responsive layouts.
4. Use the ink/body hierarchy for copy. Add a token only when an existing one cannot express the role.

### Frontend Token Mapping

- **Next.js.** Load variable Inter with `next/font` and attach its variable in the root layout. Put the dark theme and Prism custom properties in the global stylesheet. Set `color-scheme: dark`. Flatten each color path into a custom property, for example `colors.status.malicious` → `--prism-color-status-malicious`. Name gradients `--prism-gradient-spectrum`, `--prism-gradient-analysis`, `--prism-gradient-processing`, and `--prism-gradient-halo`. Resolve color references inside each gradient to the corresponding custom properties. [Next.js font API](https://nextjs.org/docs/app/api-reference/components/font)
- **Tailwind CSS.** Expose role aliases through `@theme inline` in v4. For a v3 consumer, use `theme.extend` with the same aliases. Keep the 4px utility baseline and map named Prism spacings and radii explicitly. Use the Prism gradient variables and exact font weights. [Tailwind theme variables](https://tailwindcss.com/docs/theme)
- **shadcn/ui.** Apply the following dark-theme aliases and expose the applicable properties to Tailwind. Apply semantic, focus, selected, and branded variants explicitly. Keep the component-specific states and dimensions above. [shadcn/ui theming](https://ui.shadcn.com/docs/theming)
- **Recharts.** Key each shadcn `ChartConfig` entry by stable series ID. Reference the relevant semantic or chart custom property and use its generated `--color-<series-id>` on marks. Enable `accessibilityLayer` on supported charts and supply a visible legend, keyboard-accessible detail, and the companion data table. Give the responsive chart container measurable dimensions. [shadcn/ui chart](https://ui.shadcn.com/docs/components/aria/chart) · [Recharts LineChart API](https://recharts.github.io/en-US/api/LineChart/)

| shadcn aliases | Prism source in the same order |
| --- | --- |
| `background` / `foreground` | `{colors.canvas}` / `{colors.ink}` |
| `card` / `card-foreground` | `{colors.surface-tint}` / `{colors.ink}` |
| `popover` / `popover-foreground` | `{colors.surface-raised}` / `{colors.ink}` |
| `primary` / `primary-foreground` | `{colors.inverse}` / `{colors.canvas}` |
| `secondary` / `secondary-foreground` | `{colors.surface-raised}` / `{colors.ink}` |
| `muted` / `muted-foreground` | `{colors.surface-tint}` / `{colors.muted}` |
| `accent` / `accent-foreground` | `{colors.surface-high}` / `{colors.ink}` |
| `destructive` / `destructive-foreground` | `{colors.status.error}` / `{colors.canvas}` |
| `border` / `input` / `ring` | `{colors.hairline}` / `{colors.control-border}` / `{colors.focus.ring}` |
| `radius` | `{rounded.md}` |
| `chart-1` through `chart-5` | `{colors.chart.category-1}`, `{colors.chart.category-2}`, `{colors.chart.category-3}`, `{colors.chart.category-4}`, `{colors.chart.category-5}` |

The shadcn primary alias is the white action role. Prism's `{colors.primary}` is the cyan primitive for explicit brand variants. The destructive alias styles an action. The Error status pairs its foreground with the error tint and label.

## Known Gaps

The foundation reference measures Linear's public marketing surface. Prism's working UI defaults above define application density, interaction states, security statuses, and charts. This guide specifies a dark theme. Browser rendering over imagery, focus at zoom and inside scrolling panels, keyboard navigation, and chart legibility require verification when components are built.

Duply’s Linear analysis informs the neutral foundation. Duply’s Vector analysis supplies the spectral primitives. Prism defines its own gradient stops, interaction states, and semantic and chart roles. [Linear design analysis](https://duply.ai/linear/design-md) · [Vector design analysis](https://duply.ai/vector/design-md)
