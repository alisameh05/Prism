---
version: beta
name: Prism
description: "Dispersion Plate: a precise ML evidence lab. One request enters a prism and leaves as three model bands; cool neutral plates, ink actions, mono measurements, light and dark themes."
colors:
  # Light theme values are canonical here; dark values are in the Colors section and the CSS.
  # Every path flattens to a CSS custom property: colors.status.malicious -> --prism-color-status-malicious.
  model:
    lr: "#0A8AA8"
    dt: "#3451F0"
    ann: "#8A3FE8"
  canvas: "#F5F7FA"
  canvas-deep: "#EDF0F4"
  surface: "#FFFFFF"
  surface-raised: "#FFFFFF"
  surface-high: "#E9EDF2"
  surface-panel: "#FFFFFF"
  surface-tint: "#FFFFFF"
  overlay-soft: "rgb(11 15 20 / 4%)"
  row-hover: "rgb(11 15 20 / 3%)"
  ink: "#0B0F14"
  body: "#2A323D"
  muted: "#5B6573"
  muted-on-overlay: "#535D6B"
  quiet: "#8A94A3"
  hairline: "#DCE1E8"
  hairline-strong: "#C7CED8"
  hairline-bright: "#B5BECA"
  hairline-veil: "rgb(11 15 20 / 8%)"
  control-border: "#7D8899"
  on-status: "#FFFFFF"
  action:
    ink-hover: "#252C36"
    ink-pressed: "#3A4350"
    disabled-fg: "#6B7584"
  focus:
    ring: "#0B0F14"
    offset: "#F5F7FA"
  selection:
    surface: "#E2E7EE"
    marker: "#0B0F14"
    foreground: "#0B0F14"
  status:
    legitimate: "#1B7A4B"
    legitimate-bg: "#E3F3EA"
    malicious: "#B3242B"
    malicious-bg: "#FCE9EA"
    warning: "#7A4F00"
    warning-bg: "#FFF2D2"
    information: "#2E4F80"
    information-bg: "#E6EEF8"
    error: "#A8211A"
    error-bg: "#FDECEA"
    success: "#1B7A4B"
    success-bg: "#E3F3EA"
    processing: "#4A5565"
    processing-bg: "#EBEEF2"
    unknown: "#5B6573"
    unknown-bg: "#EDEFF2"
    mock: "#6B4E00"
    mock-bg: "#FFF6DC"
    mock-stripe: "rgb(122 79 0 / 12%)"
  chart:
    total: "#2A323D"
    axis: "#7D8899"
    grid: "#E3E7ED"
    category-1: "#0F766E"
    category-2: "#B45309"
    category-3: "#BE185D"
    category-4: "#4D7C0F"
    category-5: "#475569"
    other: "#8A94A3"
    logistic-regression: "#0A8AA8"
    decision-tree: "#3451F0"
    artificial-neural-network: "#8A3FE8"
    baseline: "#8A94A3"
    matrix-0: "#F5F7FA"
    matrix-1: "#DCE3EC"
    matrix-2: "#AEBBCB"
    matrix-3: "#55667D"
    matrix-4: "#1C2531"
typography:
  display:
    fontFamily: "Geist, Segoe UI Variable, Segoe UI, system-ui, sans-serif"
    fontSize: "clamp(26px, 2.6vw, 30px)"
    fontWeight: 650
    lineHeight: 1.15
    letterSpacing: "-0.025em"
  headline:
    fontFamily: "Geist, Segoe UI Variable, Segoe UI, system-ui, sans-serif"
    fontSize: "17px"
    fontWeight: 600
    lineHeight: 1.35
    letterSpacing: "-0.01em"
  title:
    fontFamily: "Geist, Segoe UI Variable, Segoe UI, system-ui, sans-serif"
    fontSize: "16px"
    fontWeight: 600
    lineHeight: 1.4
    letterSpacing: "-0.012em"
  context:
    fontFamily: "Geist, Segoe UI Variable, Segoe UI, system-ui, sans-serif"
    fontSize: "15px"
    fontWeight: 600
    lineHeight: 1.3
    letterSpacing: "-0.01em"
  body-md:
    fontFamily: "Geist, Segoe UI Variable, Segoe UI, system-ui, sans-serif"
    fontSize: "15px"
    fontWeight: 400
    lineHeight: 1.55
    fontFeature: "\"tnum\""
  body-sm:
    fontFamily: "Geist, Segoe UI Variable, Segoe UI, system-ui, sans-serif"
    fontSize: "13.5px"
    fontWeight: 400
    lineHeight: 1.5
  nav-link:
    fontFamily: "Geist, Segoe UI Variable, Segoe UI, system-ui, sans-serif"
    fontSize: "14px"
    fontWeight: 500
    lineHeight: 1.3
  button:
    fontFamily: "Geist, Segoe UI Variable, Segoe UI, system-ui, sans-serif"
    fontSize: "14px"
    fontWeight: 500
    lineHeight: 1
  caption:
    fontFamily: "Geist Mono, Cascadia Mono, Consolas, ui-monospace, monospace"
    fontSize: "12px"
    fontWeight: 400
    lineHeight: 1.5
  label:
    fontFamily: "Geist Mono, Cascadia Mono, Consolas, ui-monospace, monospace"
    fontSize: "11px"
    fontWeight: 600
    lineHeight: 1.2
    letterSpacing: "0.04em"
  numeric:
    fontFamily: "Geist Mono, Cascadia Mono, Consolas, ui-monospace, monospace"
    fontSize: "13px"
    fontWeight: 500
    lineHeight: 1.4
    fontFeature: "\"tnum\""
  code:
    fontFamily: "Geist Mono, Cascadia Mono, Consolas, ui-monospace, monospace"
    fontSize: "13px"
    fontWeight: 400
    lineHeight: 1.6
rounded:
  xs: "4px"
  sm: "6px"
  md: "8px"
spacing:
  xxs: "4px"
  xs: "8px"
  sm: "12px"
  md: "16px"
  lg: "24px"
  xl: "32px"
components:
  button-primary:
    backgroundColor: "{colors.ink}"
    textColor: "{colors.canvas}"
    typography: "{typography.button}"
    rounded: "{rounded.sm}"
    height: "36px"
    padding: "0 14px"
  button-primary-hover:
    backgroundColor: "{colors.action.ink-hover}"
  button-primary-active:
    backgroundColor: "{colors.action.ink-pressed}"
  button-secondary:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    typography: "{typography.button}"
    rounded: "{rounded.sm}"
    height: "36px"
    padding: "0 14px"
  button-secondary-hover:
    backgroundColor: "{colors.surface-high}"
  button-ghost:
    textColor: "{colors.body}"
    rounded: "{rounded.sm}"
    height: "36px"
    padding: "0 14px"
  text-link:
    textColor: "{colors.ink}"
    typography: "{typography.body-sm}"
  text-input:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    rounded: "{rounded.sm}"
    height: "40px"
    padding: "8px 12px"
  select-trigger:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    rounded: "{rounded.sm}"
    height: "36px"
    padding: "0 10px 0 12px"
  select-popup:
    backgroundColor: "{colors.surface-raised}"
    textColor: "{colors.ink}"
    rounded: "{rounded.md}"
    padding: "4px"
  nav-link:
    textColor: "{colors.body}"
    typography: "{typography.nav-link}"
    rounded: "{rounded.sm}"
    height: "40px"
    padding: "0 12px 0 15px"
  nav-link-active:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
  selection:
    backgroundColor: "{colors.selection.surface}"
    textColor: "{colors.selection.foreground}"
    rounded: "{rounded.sm}"
  status-label:
    backgroundColor: "{colors.status.unknown-bg}"
    textColor: "{colors.status.unknown}"
    typography: "{typography.label}"
    rounded: "{rounded.xs}"
    height: "24px"
    padding: "2px 8px"
  tooltip:
    backgroundColor: "{colors.ink}"
    textColor: "{colors.canvas}"
    rounded: "{rounded.sm}"
    padding: "6px 9px"
  panel:
    backgroundColor: "{colors.surface-panel}"
    textColor: "{colors.ink}"
    rounded: "{rounded.md}"
    padding: "20px 24px 24px"
  feature-card:
    backgroundColor: "{colors.surface-panel}"
    textColor: "{colors.ink}"
    rounded: "{rounded.md}"
    padding: "20px 24px 24px"
  chart-panel:
    backgroundColor: "{colors.surface-panel}"
    textColor: "{colors.body}"
    rounded: "{rounded.md}"
    padding: "20px 24px 24px"
  product-frame:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.body}"
    rounded: "{rounded.md}"
    padding: "16px"
  code-block:
    backgroundColor: "{colors.canvas}"
    textColor: "{colors.body}"
    typography: "{typography.code}"
    rounded: "{rounded.md}"
    padding: "14px"
  table:
    textColor: "{colors.body}"
    typography: "{typography.body-sm}"
    rounded: "{rounded.md}"
  figure-caption:
    textColor: "{colors.muted}"
    typography: "{typography.caption}"
  skeleton:
    backgroundColor: "{colors.surface-high}"
    rounded: "{rounded.xs}"
    height: "14px"
---

# Design System: Prism

## Overview

**Creative North Star: "Dispersion Plate"**

Prism reads like a figure plate in a lab notebook: one HTTP request comes in as a single ray, passes through a prism, and leaves as three model bands: Logistic Regression, Decision Tree and the Artificial Neural Network. That image is the core idea and the product's signature. It sits at the head of the Testing Lab as the model bench (the figure's three bands run straight into the three model options), the selected model's band is the thick one, and the same three band colours mark those models in every chart, key and picker. Everything else is quiet: cool neutral plates, hairline rules, near-black (or near-white) ink, and measurements set in mono.

The mood is **bold and technical, but calm**. The evaluator should feel they are looking at an instrument, not a marketing site. Hierarchy comes from position, size and weight, not from colour. Colour is reserved for meaning: the three models, the verdicts (legitimate / malicious) and application states. Density is balanced. A laptop screen shows the shell, a page title and two or three panels with no cramped 9–10px text.

This system replaces an earlier dark, cyan-led look that read as a generic copy of a well-known product site. Confirmed rejections: gradient-washed marketing surfaces, glow, glass, neon, decorative looping motion, uppercase eyebrows above headings, and a coloured stripe on one side of a rounded box.

**Key Characteristics:**
- One signature figure (ray → prism → three bands), reused as the 404 figure and the brand mark.
- Ink is the action colour: primary buttons, focus rings, tab indicators and selected states are ink, never a brand hue.
- The three model colours are fixed identities, never decoration.
- Mono only for data and measurement: numbers, revisions, IDs, badges, figure captions.
- Light and dark themes are equal citizens. The default follows the laptop's setting, and a switch in the header overrides it.
- Motion guides the eye (arrival, selection, loading, status change) and has a reduced-motion fallback everywhere.

## Colors

Cool, low-chroma neutrals carry the whole interface. Three saturated model bands and a small set of status pairs carry all meaning.

### Model bands (the only spectral colour)

| Model | Token | Light | Dark | Code |
| --- | --- | --- | --- | --- |
| Logistic Regression | `{colors.model.lr}` = `{colors.chart.logistic-regression}` | `#0A8AA8` | `#2EC4E6` | LR |
| Decision Tree | `{colors.model.dt}` = `{colors.chart.decision-tree}` | `#3451F0` | `#7088FF` | DT |
| Artificial Neural Network | `{colors.model.ann}` = `{colors.chart.artificial-neural-network}` | `#8A3FE8` | `#B07CFF` | ANN |

Model bands are for marks: chart series, the 3px band swatch in model pickers, the dispersion figure and table keys. They pass 3:1 against the canvas as graphics (light LR is 3.75:1) but are **not** text colours. Model names stay in ink beside the swatch.

### Neutral

| Role | Token | Light | Dark | Use |
| --- | --- | --- | --- | --- |
| Canvas | `{colors.canvas}` | `#F5F7FA` | `#0B0F14` | Page background |
| Canvas deep | `{colors.canvas-deep}` | `#EDF0F4` | `#080B0F` | Sidebar rail |
| Surface | `{colors.surface}` | `#FFFFFF` | `#141A21` | Controls, active nav plate |
| Surface raised | `{colors.surface-raised}` | `#FFFFFF` | `#1A212A` | Popovers, select popup |
| Surface high | `{colors.surface-high}` | `#E9EDF2` | `#202933` | Hover fill, highlighted option, skeleton |
| Surface panel | `{colors.surface-panel}` | `#FFFFFF` | `#10151B` | Panels and cards |
| Ink | `{colors.ink}` | `#0B0F14` | `#F2F5F8` | Headings, primary action, focus |
| Body | `{colors.body}` | `#2A323D` | `#C9D1DC` | Running text |
| Muted | `{colors.muted}` | `#5B6573` | `#8C97A6` | Secondary text, captions, icons |
| Quiet | `{colors.quiet}` | `#8A94A3` | `#5D6875` | Decorative only (separators). Never text. |
| Hairline | `{colors.hairline}` | `#DCE1E8` | `#222A34` | Panel borders, table rules |
| Hairline strong | `{colors.hairline-strong}` | `#C7CED8` | `#2E3844` | Control borders, active nav plate edge |
| Hairline bright | `{colors.hairline-bright}` | `#B5BECA` | `#3A4553` | Scrollbar thumb, link underline |
| Control border | `{colors.control-border}` | `#7D8899` | `#6F7B8C` | Inputs and field outlines (3:1+) |
| Row hover | `{colors.row-hover}` | ink 3% | ink 3% | Table row hover |

### Interaction, focus and selection

| Role | Token | Light | Dark |
| --- | --- | --- | --- |
| Ink hover / pressed | `{colors.action.ink-hover}` / `{colors.action.ink-pressed}` | `#252C36` / `#3A4350` | `#DCE3EA` / `#C5CED8` |
| Disabled text | `{colors.action.disabled-fg}` | `#6B7584` | `#7D8796` |
| Focus ring / offset | `{colors.focus.ring}` / `{colors.focus.offset}` | `#0B0F14` / `#F5F7FA` | `#F2F5F8` / `#0B0F14` |
| Selection surface / marker / text | `{colors.selection.surface}` / `.marker` / `.foreground` | `#E2E7EE` / ink / ink | `#1E2833` / ink / ink |

Browser surfaces follow the palette: `::selection` uses the selection pair, the caret and `accent-color` are ink, and the scrollbar is `{colors.hairline-bright}` on transparent.

### Semantic status

Each status is a foreground + background pair. Always show a label and an icon with it.

| Status | Light fg / bg | Dark fg / bg | Label · icon |
| --- | --- | --- | --- |
| Legitimate `{colors.status.legitimate}` | `#1B7A4B` / `#E3F3EA` | `#6CCB95` / `#12251B` | Legitimate · shield check |
| Malicious `{colors.status.malicious}` | `#B3242B` / `#FCE9EA` | `#FF7B84` / `#3A1A1F` | Malicious · shield alert |
| Warning `{colors.status.warning}` | `#7A4F00` / `#FFF2D2` | `#F0C46A` / `#2E2513` | Warning · triangle |
| Information `{colors.status.information}` | `#2E4F80` / `#E6EEF8` | `#9DB7D8` / `#1B2533` | Info · circle i |
| Error `{colors.status.error}` | `#A8211A` / `#FDECEA` | `#FF8A75` / `#351A17` | Error · circle x |
| Success `{colors.status.success}` | `#1B7A4B` / `#E3F3EA` | `#6CCB95` / `#12251B` | Success · circle check |
| Processing `{colors.status.processing}` | `#4A5565` / `#EBEEF2` | `#B6BEC9` / `#1F262F` | Processing · spinner |
| Unknown `{colors.status.unknown}` | `#5B6573` / `#EDEFF2` | `#A0A8B4` / `#22272E` | Unclassified · circle help |
| Mock `{colors.status.mock}` | `#6B4E00` / `#FFF6DC` + stripe | `#F0C46A` / `#2B2412` + stripe | Development mock · warning edge |

Classifications describe a request, warnings and information describe context, errors and success describe application outcomes, and processing describes active work. **Mock** marks development-only mock models: clear but calm, a diagonal 10px stripe (`{colors.status.mock-stripe}`) inside a warning-edged badge, never a full-screen alarm.

### Contrast (measured)

Light: ink/canvas 17.9, body/canvas 12.1, muted/canvas 5.5, muted/surface 5.9, legitimate pair 4.7, malicious pair 5.6, warning pair 6.4, mock pair 7.2. Dark: ink/canvas 17.6, body/canvas 12.5, muted/canvas 6.5, muted/surface 5.9, legitimate pair 8.1, malicious pair 6.3, warning pair 9.2. Control border vs canvas: 3.3 (light), 4.5 (dark).

### Named Rules

**The Ink Rule.** The action colour is ink. Buttons, focus rings, tab indicators, checked states and the selected-nav plate's text are ink. No brand hue on controls.

**The Three Bands Rule.** LR, DT and ANN keep their band colour, order (LR, DT, ANN) and code everywhere. A band colour never encodes anything else, and nothing else uses a band colour.

**The Meaning-Only Colour Rule.** Outside the bands and the status pairs, the screen is neutral. Emphasis comes from size, weight, position and a stronger hairline, not from tinting.

## Typography

**Sans:** Geist (via `next/font/google`, downloaded at build, so it works offline), falling back to Segoe UI Variable / Segoe UI / system-ui.
**Mono:** Geist Mono, falling back to Cascadia Mono / Consolas / ui-monospace.

**Character:** a single engineered sans family with its own mono twin. Headings are heavy and tight-tracked. Measurements, revisions and IDs switch to mono so the eye can tell "a value" from "a sentence" at a glance. Body text uses tabular figures (`font-feature-settings: "tnum"`).

### Hierarchy

- **Display** (650, `clamp(26px, 2.6vw, 30px)`, 1.15, −0.025em): one page title (`h1`). Focus moves to it after navigation (`tabIndex={-1}`).
- **Headline** (600, 17px, 1.35): empty/error state titles, dialog titles.
- **Title** (600, 16px, 1.4, −0.012em): panel and card titles (`.prism-card-title`).
- **Context** (600, 15px): the header's current section label and crumb.
- **Body md** (400, 15px, 1.55): base text. Keep line length ≤ 70ch.
- **Body sm** (400, 13.5px, 1.5): panel descriptions, table cells, select options.
- **Nav link** (500, 14px; active 600).
- **Caption** (mono 400, 12px, 1.5): figure captions ("Fig. 3 — …") and meta lines.
- **Label** (mono 600, 11px, +0.04em, uppercase): status badges only.
- **Numeric** (mono 500, 13px, tabular): numbers in tables, KPI values, revisions (`sha256:` + 12 hex + "…", full value in `title` and screen-reader text).
- **Code** (mono 400, 13px, 1.6): request evidence. Always plain text, selectable, scrolling inside its block.

### Named Rules

**The Mono-Means-Measured Rule.** Mono is used only for data and measurement: numbers, revisions, IDs, HTTP evidence, badges and figure captions. Never for headings or prose.

**The No-Eyebrow Rule.** No small uppercase label above a heading. The header already says where you are. A heading may be followed by a caption or description, never preceded. (Page bodies still have legacy eyebrows. Remove them in each page's redesign.)

**The 12px Floor.** No readable text below 12px, except the 11px mono status label. Legacy page styles at 9–10px are to be lifted in their page pass.

## Layout

**Shell.** A fixed left sidebar (276px, collapsible to a 72px icon rail, choice saved in `localStorage` key `prism-sidebar-collapsed`) and a workspace to the right. The workspace header is one **header bar** (60px): current section icon + label (+ "› Request detail / Alert detail" crumb on detail routes) on the left. On the right: the simulation run badge ("Simulation · Running", only while a run is active or needs attention; it links to the simulation controls), the API status badge and the theme switch.

**Model selection lives only where it is used.** The Testing Lab owns the full picker (the model bench). The Overview's benchmark snapshot has a compact LR / DT / ANN switch (`ModelBandSwitch`). Both set the same shared selection (`ModelSelectionContext.selectModel`). The header no longer carries a model picker or model line.

**Content.** `main.prism-main`: max-width 1600px, centred, 32px padding. Page stacks use 20–24px gaps, and panels sit in one or two columns.

**Spacing scale.** 4 · 8 · 12 · 16 · 24 · 32px (`{spacing.xxs}`–`{spacing.xl}`). Panel padding is 20px top / 24px sides. Header bar padding is 0 32px.

**Responsive.**

| Width | Behaviour |
| --- | --- |
| ≥1024px | Sidebar visible (expanded or collapsed). Two-column panels where both stay readable. |
| ≤1023px | Sidebar hidden. A ☰ menu button in the header bar opens a native modal `<dialog>` with the same navigation and the theme switch. |
| ≤767px | Side-by-side page headings stack (title above description, divider removed). |
| ≤639px | The header stops being sticky and scrolls away with the page. Main padding 16px, panels 16px, the model bench hides its figure and keeps the options, and wide tables scroll inside their panel (keyboard-focusable scroll region). |
| `pointer: coarse` | Every interactive control gets at least a 44×44px hit area; visual size stays as on desktop. |

**Mobile menu focus.** Opening the dialog moves focus into it (native `showModal`). Escape or choosing a link closes it, and focus returns to the ☰ button. On every route change, focus moves to the page `h1`.

## Elevation & Depth

Flat by default. Depth comes from tonal plates (canvas → canvas-deep rail → white or dark panels) and hairline borders, not from shadow. The only shadow is the popover shadow for things that float above the page (select popup, menus):

- **Popover** (`--prism-shadow-popover`): light `0 12px 32px -12px rgb(11 15 20 / 22%), 0 2px 6px -2px rgb(11 15 20 / 10%)`; dark `0 16px 40px -12px rgb(0 0 0 / 60%), 0 2px 6px -2px rgb(0 0 0 / 40%)`.

**The Flat Plate Rule.** Panels, cards, tables and the sidebar never cast shadows. If something needs to stand out, give it a stronger hairline or a surface step, not a glow.

## Shapes

Three radii only: **4px** (`{rounded.xs}`: status badges, skeleton lines), **6px** (`{rounded.sm}`: buttons, inputs, select trigger, nav items, tooltips) and **8px** (`{rounded.md}`: panels, tables, popovers, code blocks). Legacy page styles still contain a few 5px, 7px and 10px corners; fold them into these three in each page pass. No pills, no fully round buttons except the circular theme-switch icon area. Borders are 1px hairlines. The only 2px line is the ink tab indicator, and the only 3px line is the selected model band.

The recurring silhouette is the **dispersion figure**: a 1.5px ray, a triangle prism outlined in ink and filled with the surface colour, and three rounded band strokes that fan out and run level. It appears as the Testing Lab model bench (`ModelBench`), in each manual prediction result (the ray leaves as the one band of the model that answered), as the brand mark (`PrismMark`, 28×28) and as Fig. 404 on the not-found page (one dashed exit ray, meaning "nothing to measure").

## Components

All shared pieces live in `web/components/`. Page chats should **use these, not re-create them**.

| Need | Use | File |
| --- | --- | --- |
| Button | `Button` (variants default/secondary/outline/ghost/destructive/destructive-outline/link; sizes xs/sm/default/lg/icon*; `loading`) | `ui/button.tsx` |
| Status / verdict | `StatusIndicator` (cross-fades on change) or `Badge` | `prism/status-indicator.tsx`, `ui/badge.tsx` |
| Loading | `LoadingState` (spinner + shimmer label; `skeletonRows` for table/tile placeholders), `Skeleton`, `Spinner` | `prism/status-indicator.tsx`, `ui/skeleton.tsx`, `ui/spinner.tsx` |
| Empty / error / unavailable | `EmptyState`, `ErrorState` (`role=alert`), `UnavailableState` | `prism/status-indicator.tsx` |
| Panels | `PrismCard`, `PrismCardHeader`, `PrismCardTitle`, `PrismCardContent`, `PrismPanelHeading` | `prism/shared-ui.tsx` |
| Figure caption | `PrismFigureCaption figure="Fig. 2"` | `prism/shared-ui.tsx` |
| Entrance for content outside the page root | `PrismReveal index={n}` | `prism/shared-ui.tsx` |
| Tabs | `PrismTabs` + `PrismTab` (sliding ink indicator) | `prism/shared-ui.tsx` |
| Table | `PrismTable` (wrap scrolls; `.numeric` cells are mono, right-aligned) | `prism/shared-ui.tsx` |
| Dropdown | `Select`, `SelectTrigger`, `SelectPopup`, `SelectItem` (Base UI) | `ui/select.tsx` |
| Tooltip | `Tooltip`, `TooltipTrigger`, `TooltipPopup` | `ui/tooltip.tsx` |
| Counting number | `NumberTicker value={measured} decimalPlaces suffix` | `magicui/number-ticker.tsx` |
| New rows in a list | `AnimatedList` (highlights only rows added after first render) | `magicui/animated-list.tsx` |
| Model colour / code | `modelIdentity[modelId]` → `{ code, band, series }` | `lib/prism/model-identity.ts` |
| Chart animation | `{...prismChartAnimation}` on each Recharts series | `prism/chart-config.ts` |
| Model picker (Testing Lab) | `ModelBench` (figure + `RadioGroup` options) | `prism/model-bench.tsx`, `ui/radio-group.tsx` |
| Compact model switch | `ModelBandSwitch` (per-option `disabled`) | `prism/model-band-switch.tsx` |
| Confirmation | `AlertDialog`, `AlertDialogPopup` (`initialFocus` / `finalFocus`), `AlertDialogTitle`, `AlertDialogDescription`, `AlertDialogFooter`, `AlertDialogClose` | `ui/alert-dialog.tsx` |
| Number stepper | `NumberField`, `NumberFieldGroup`, `NumberFieldDecrement`, `NumberFieldInput`, `NumberFieldIncrement` | `ui/number-field.tsx` |
| Determinate progress | `Progress` + `ProgressLabel`, `ProgressValue`, `ProgressTrack`, `ProgressIndicator` (ink bar, `n / total`) | `ui/progress.tsx` |
| Staggered reveal of a result | `AnimatedGroup stagger delay` (6px rise + fade per child) | `motion-primitives/animated-group.tsx` |
| Label that changes with state | `TextMorph` (control labels only, e.g. Start → Pause → Resume) | `motion-primitives/text-morph.tsx` |
| Small count that changes in place | `SlidingNumber` (integers; digits roll; plain text under reduced motion) | `motion-primitives/sliding-number.tsx` |
| Floating panel of controls | `Popover`, `PopoverTrigger`, `PopoverPopup`, `PopoverTitle`, `PopoverDescription` | `ui/popover.tsx` |
| On/off and segmented choices | `Toggle`; `ToggleGroup` + `ToggleGroupItem` (pressed item is ink) | `ui/toggle.tsx`, `ui/toggle-group.tsx` |
| Paging | `Pagination`, `PaginationContent`, `PaginationItem`, `PaginationPrevious`, `PaginationNext` | `ui/pagination.tsx` |
| Scrolling evidence | `ScrollArea viewportLabel` (focusable viewport, thin thumb) | `ui/scroll-area.tsx` |
| Request rows and model marks | `TrafficTable`, `ModelMark`, `TrafficVerdictBadge`, `MockTag` | `prism/traffic-shared.tsx` |

### Buttons

- **Shape:** 6px radius, 36px tall (`size="default"`), 14px label, weight 500, 1px border.
- **Primary (default):** ink fill, canvas text. Hover `{colors.action.ink-hover}`, pressed `{colors.action.ink-pressed}`. Use one per panel at most.
- **Secondary:** surface fill, hairline-strong border, ink text. Hover surface-high.
- **Outline / Ghost:** for toolbars and low-emphasis actions. **Destructive:** malicious fill, or outline with malicious text.
- **Loading:** `loading` keeps the label width, overlays a spinner and sets `aria-disabled`.
- **Focus:** 2px ink outline, 2px offset, plus a 2px canvas halo so it shows on any surface.

### Status labels

Mono 11px, uppercase, 600, 4px radius, 24px tall (20px `size="sm"`), 14px icon + 6px gap, foreground/background from the status pair. Status changes cross-fade (150ms, 3px rise). Under reduced motion they swap instantly. Use `role="status"` / polite live regions for progress, and `role="alert"` only for errors that need attention now.

### Panels (cards, chart panels, evidence frames)

- **Corner style:** 8px. **Background:** `{colors.surface-panel}`. **Border:** 1px `{colors.hairline}`. **Shadow:** none.
- **Padding:** header 20px 24px 0; content 20px 24px 24px (16px on ≤639px).
- Keep a panel's title, scope, status and recovery action inside the panel. Figures inside panels carry a `PrismFigureCaption` ("Fig. n — what it shows, units, n").
- `{components.feature-card}`, `{components.chart-panel}` and `{components.product-frame}` are all this panel. Product-frame is the inner surface (16px padding) that holds request evidence or a capture.

### Request evidence (code block)

`{components.code-block}`: canvas background inside the panel, 1px hairline border, 8px radius, 14px padding, body-colour mono 13px/1.6, `white-space: pre-wrap` or horizontal scroll as the page needs. Rendered **as plain text only**, never as HTML. Selectable, internally scrollable, keyboard-focusable when it scrolls.

### Inputs and the model picker

- **Text input:** 40px, 1px `{colors.control-border}`, 6px radius, surface fill. Hover border muted. Invalid border uses `{colors.status.error}` and the field is linked to its message.
- **Select:** Base UI Select (no longer the model picker; see the model bench). The trigger is 36px with a hairline-strong border and a chevrons icon. The popup is surface-raised with the popover shadow, 8px radius, 4px padding, scaling from 0.98. Each option shows the model's 3px band, its name, and in muted text its readiness ("Trained · rev", "Development mock", "Unavailable"). Unavailable options are disabled with the reason in text.

### Navigation (sidebar)

- **Items:** 40px tall, 18px icon, 14px label, body colour. Hover overlay-soft and ink.
- **Active:** a white (dark: surface) plate with a hairline-strong border and ink 600 text. The plate **glides** between items (shared `layoutId`, glide spring). No side stripe.
- **Collapsed (72px):** icons only. Each link gets an `aria-label`, and a tooltip on hover or focus shows the page name. "Collapse / Expand" sits at the bottom above the footnote ("Local analysis — Evidence stays on this device").
- **Compact (≤1023px):** native dialog menu (see Layout).

### Tabs

Text tabs (44px min), muted → ink on hover and selected. A 2px ink indicator under the selected tab **slides** to the new tab (glide spring). Arrow keys, Home and End move selection, and focus stays on the active tab. Used by `PrismTabs`, the Testing Lab mode tabs and the Live Traffic view tabs.

### Signature: model bench

`ModelBench` heads the Testing Lab. Three columns: copy (title "Model", one-line explanation, a `role=status` line naming the model in use or why none is usable, and "Check model availability"), the dispersion figure (SVG 200×184) and the three options (56px rows, 8px gaps). Each band ends exactly at the vertical centre of its option, so the figure reads as one ray dispersing into the three choices. While availability is being checked, the bands are neutral dashed placeholders with no motion. Once known, ready bands draw in once (600ms, 60ms apart); the selected band is 3px and the others 1.5px; unavailable models are dashed (2 3) in their own colour and their option is dashed and disabled with the reason in text. A marker dot springs to the selected band, and an ink-outlined selection plate glides between options (glide spring). Options are a Base UI radio group (arrow keys move and select). The figure is `aria-hidden`; the options and the status line carry the facts. At ≤1279px the copy moves above the figure; at ≤639px the figure is hidden.

### Charts

Use a neutral plot panel, gridlines `{colors.chart.grid}`, axes `{colors.chart.axis}`, 12px labels, 2px data strokes. Every series spreads `prismChartAnimation` (draws once, 80ms delay, 600ms ease-out). Recharts 3 skips it under reduced motion. Keep series keys stable so a refresh never replays the draw-in. State units in the axis or caption, give exact values without hover, and pair every chart with an accessible table or summary.

| Model | Colour | Line style | Marker |
| --- | --- | --- | --- |
| Logistic Regression | `{colors.chart.logistic-regression}` | Solid | Circle |
| Decision Tree | `{colors.chart.decision-tree}` | Dash 8/4 | Square |
| Artificial Neural Network | `{colors.chart.artificial-neural-network}` | Dash-dot 8/3/2/3 | Triangle |

- **Traffic:** total requests use `{colors.chart.total}`. Classified traffic uses the legitimate / malicious / unknown status foregrounds (solid circle, dashed triangle, dotted square).
- **Attack categories:** horizontal count bars with direct labels. Slots `category-1…5` are assigned by canonical category ID order and persist. `{colors.chart.other}` is used for an explicit "Other" bucket only.
- **Reference or chance lines:** `{colors.chart.baseline}`, dotted, with a text label.
- **Confusion matrix:** actual classes in rows, predicted in columns, row-normalised fills with counts and row %. Missing or zero-total rows use the panel colour, neutral hatching and a visible "N/A".

| Cell share | Fill | Label (light) | Label (dark) |
| --- | --- | --- | --- |
| 0% | `{colors.chart.matrix-0}` | ink (17.9) | ink (16.8) |
| >0–25% | `{colors.chart.matrix-1}` | ink (14.9) | ink (13.8) |
| >25–50% | `{colors.chart.matrix-2}` | ink (9.9) | ink (9.1) |
| >50–75% | `{colors.chart.matrix-3}` | canvas (5.5) | canvas (6.4) |
| >75–100% | `{colors.chart.matrix-4}` | canvas (14.4) | canvas (14.9) |

### Theme switch

A sun/moon icon button in the header (and in the mobile menu). It switches with a circular reveal from the button (View Transitions API, 450ms). If unsupported or under reduced motion, it switches instantly. The choice is stored in `localStorage` key `prism-theme`. With nothing stored, the theme follows the OS and keeps following it. An inline head script applies the theme before first paint, so there is no flash.

## Motion

Motion exists to show **arrival, selection, loading and change**. It never decorates and never loops in the background. Tokens are defined once in `web/lib/prism/motion.ts` and mirrored as CSS variables (`--prism-duration-*`, `--prism-ease-*`).

| Token | Value | Used for |
| --- | --- | --- |
| instant | 100ms | Press feedback |
| fast | 150ms | Hover, status cross-fade, popup open/close, tooltip |
| base | 220ms | Sidebar collapse, selection highlight, tab indicator |
| entrance | 320ms | One panel's entrance |
| stagger | 40ms | Gap between consecutive entering panels (cap 200ms) |
| draw | 600ms | Dispersion rays, chart series, number count-up |
| theme | 450ms | Theme circle reveal |
| highlight | 1200ms | New-row highlight fade |
| ease-out | `cubic-bezier(0.16, 1, 0.3, 1)` | Everything that arrives or settles |
| ease-in-out | `cubic-bezier(0.65, 0, 0.35, 1)` | Moving between two resting places |
| spring glide | stiffness 520, damping 42, mass 0.9 | Nav plate, tab indicator, band marker |
| spring arrive | stiffness 350, damping 40 | New list rows settling |

**What animates:**
- **Testing Lab moments:** a manual result's ray draws into the answering model's band (150ms + 360ms), then verdict, class, confidence and duration rise in 90ms apart; a new result cross-fades the previous one out (150ms). While analyzing, the button keeps its width with a spinner and the result area shows the shimmer label with skeleton lines. The simulation transport bar animates its layout (220ms) as Stop appears and the main button's label morphs Start → Pause → Resume. The CSV drop zone turns solid ink, lifts to surface-high and nudges its icon 4px up while a file is dragged over it.
- **Page entrance:** each direct child of the page root rises 8px and fades in (320ms, 40ms stagger) when it is inserted, on navigation or when its data arrives. Re-renders don't replay it (CSS in `globals.css`, `.prism-main > * > *`). Use `PrismReveal` for nested content that needs the same entrance.
- **Row arrival:** a row that appears after the table or list first rendered gets a one-time selection-surface highlight (1200ms). Rows already present never flash. Use `AnimatedList` for lists, or `TrafficTable trackArrivals` for table rows.
- **Selection:** the nav plate, tab indicator and model band marker glide with the glide spring. The sidebar animates only when the user collapses or expands it. A saved collapsed state is applied without motion on load.
- **Loading:** spinner + shimmer label + optional skeleton lines. The shimmer is the one gradient text in the system and is allowed only on loading labels.
- **Status change:** badges cross-fade (150ms) keyed on status + label.
- **Numbers:** `NumberTicker` counts once, from 0 to the **measured** value, over 600ms when it scrolls into view. Later measured changes settle in 220ms, so a live count never trails the real one. The exact value is always present for screen readers.

**Reduced motion** (`prefers-reduced-motion: reduce`): `MotionConfig reducedMotion="user"` drops transform motion in React, and width or stroke changes read `useReducedMotion()` to jump. A global CSS rule collapses CSS animations, delays and transitions to ~0ms, and spinners, skeletons and row highlights stop. Numbers show their final value, charts render complete, and the theme switches instantly. Every state still lands; only the movement is removed.

**The Honest Numbers Rule.** Never animate to a value that wasn't measured, never fake arrival with timers, and never replay an entrance on refresh to suggest new data.

## Do's and Don'ts

### Do:
- **Do** use ink for every action and selected state, and the three model bands only for LR / DT / ANN.
- **Do** pair every status colour with a label and an icon, and every model colour with its name or code.
- **Do** set numbers, revisions, IDs and evidence in Geist Mono with tabular figures, and shorten revisions to `sha256:` + 12 hex + "…" with the full value in `title` and screen-reader text.
- **Do** caption figures in mono: "Fig. n — what, units, sample size".
- **Do** build page states from `LoadingState` / `EmptyState` / `ErrorState` / `UnavailableState` so every page loads, empties and fails the same way.
- **Do** keep 44×44px hit areas on touch, visible 2px ink focus rings, and keyboard access to scrolling tables.
- **Do** check both themes. Every surface, chart and badge must read in light and dark.

### Don't:
- **Don't** put an uppercase eyebrow above a heading, or a coloured stripe on one side of a rounded panel.
- **Don't** use gradients, glow, glass, neon or shadows on panels. The only shadow is the popover shadow, and the only gradient is the loading shimmer.
- **Don't** add looping or ambient background motion, or animate anything that doesn't mark arrival, selection, loading or change.
- **Don't** use a model band colour for text, decoration, categories or emphasis.
- **Don't** render request text or CSV cells as HTML, or put them into URLs, titles or logs.
- **Don't** set readable text below 12px (status labels at 11px mono are the one exception).
- **Don't** add new colours or radii: extend this file first if a role is truly missing.

## Page adoption checklist

Each page redesign chat works through its section and ticks every item, or states why an item does not apply. Counts were taken when the shell landed; recount before starting.

### Every page (do these on each one)

- [ ] Remove every uppercase eyebrow above a heading (The No-Eyebrow Rule).
- [ ] Drop or rewrite a page title that only repeats the header's section label. Keep exactly one `h1` with `tabIndex={-1}`.
- [ ] Replace page-specific buttons (`lab-button`, `lab-button-primary`, `*-text-button`) with `Button` from `ui/button.tsx`: `default` for the one primary action, `secondary`/`outline` for others, `ghost` or `link` for text actions, `loading` for in-flight work.
- [ ] Replace hand-made status text and chips with `StatusIndicator` or `Badge`, always with label + icon.
- [ ] Replace custom loading, empty and error blocks with `LoadingState` (add `skeletonRows` when a table or tile grid is loading), `EmptyState`, `ErrorState` and `UnavailableState`.
- [ ] Lift all readable text to 12px or more. Legacy page CSS still has about 180 declarations at 9–11px.
- [ ] Fold radii into 4 / 6 / 8px, and remove any remaining shadows on panels.
- [ ] Put measured numbers, revisions and IDs in mono with tabular figures, and caption figures with `PrismFigureCaption` ("Fig. n — what, units, n").
- [ ] Use `PrismTabs`/`PrismTab` (sliding indicator) for any tab set, and `Select` from `ui/select.tsx` for dropdowns.
- [ ] Use `PrismReveal` (In View) for panels that appear below the fold. Direct children of the page root already get the entrance from CSS.
- [ ] Check light, dark, 1440px, ≤1023px, 375px, keyboard focus and reduced motion. Keep every existing route, state and test passing.

### Overview — `app/page.tsx`, `components/prism/overview-dashboard.tsx`

Done in the Overview pass (styles under `.ov-*` in `globals.css`). The page has two zones: **Observed activity** (model predictions, white panels, "Model predictions" badge) and **Measured benchmark** (held-out test, a ruled plate on the canvas tone with a 3px double hairline and a "Held-out test" badge).

- [x] All eyebrows removed; one `h1` with a side lede (Testing Lab heading pattern).
- [x] All buttons on `Button` (`loading` on Refresh; links through `Button render={<Link />}`).
- [x] Readiness is one strip: a large verdict, the selected model and revision, then seven tracker cells (LR, DT, ANN with bands, Service, History, Samples, Evidence). Each cell has a 4px state tick (solid success, striped mock, dashed unavailable), a coss `Tooltip` with the full detail, and the same detail as screen-reader text. Issues and an active simulation are listed under the strip with their routes.
- [x] Summary values are one ruled strip of large mono readouts (`NumberTicker`), with a malicious-share `Meter`.
- [x] Time range is a `PrismTabs` row (24h · 7d · 30d · All); model source is `Select`.
- [x] Request volume is a Recharts area (2px total line, 9% flat fill, `prismChartAnimation`), Fig. 1 caption and data table. An empty history keeps the chart frame (gridlines, dashed zero line) with `Empty` and Open Testing Lab.
- [x] Attack distribution is a bar list (after Tremor BarList): tinted bars in the fixed category slots grow once (600ms), each row links to Threat Analysis, Fig. 2 caption and data table.
- [x] Recent alerts are compact log rows in `AnimatedList` (only alerts that arrive after first render highlight), with a confidence `Meter`; they sit beside the measured benchmark.
- [x] Held-out macro F1 and accuracy count up with `NumberTicker`; missing values show "N/A" with no motion; split, dataset, n and protocol are listed in mono with full values in `title` and screen-reader text.

### Live Traffic & Request detail — `app/traffic/**`, `traffic-dashboard.tsx`, `request-history-panel.tsx`, `request-detail.tsx`, `simulation-traffic.tsx`, `traffic-shared.tsx`

Done in the Live Traffic pass (styles under `.tr-*` in `globals.css`; Threat Analysis now reuses the `.tr-*` ledger, filter and detail styles).

- [x] Eyebrows removed; one `h1` with a side lede (Overview heading pattern). View tabs use `PrismTabs`; run-scoped views are links styled as the same tabs.
- [x] All buttons on `Button`; links through `Button render={<Link />}`. Verdicts use `StatusIndicator` through `TrafficVerdictBadge`.
- [x] Both tables share `TrafficTable` (ledger rows, one line per prediction): time, method + endpoint (the row's link; its hit area covers the whole row), verdict badge + category, confidence, inference ms, `ModelMark` (band + LR/DT/ANN, name and revision in a tooltip and screen-reader text) + mode, striped Mock badge. Sortable headers (Time, Confidence, Inference) carry `aria-sort`.
- [x] Live Stream rows that arrive after first render drop in 8px (`AnimatePresence`, arrive spring) and take the 1200ms highlight; rows already shown never move. A history refresh dims the table (opacity) instead of replaying anything.
- [x] One live status bar: a dot that breathes only while live, the display state ("Live", "Catching up", "Display paused", "Display up to date", "Display updates unavailable") cross-fading, the waiting count as a `SlidingNumber`, the run status badge, run, model and revision, and Pause/Resume display (`TextMorph` label). The paused bar steps to surface-high.
- [x] Search + **Filters** popover (coss `Popover`): verdict `ToggleGroup`, mode, model, category, source and time `Select`s, custom range; applied filters are removable chips with **Clear filters**. Counts use `NumberTicker`; paging uses coss `Pagination`.
- [x] Request detail: back link, method + endpoint heading, a ruled summary strip (verdict, class + category, confidence with ink `Meter`, duration), a provenance line (model, revision tooltip, provider, mode, run link), the alert link, then request text as plain text in a coss `ScrollArea` code block with a **Wrap lines** `Toggle`. The CSV reference label shows only when supplied, apart from the verdict.

### Threat Analysis & Alert detail — `app/threats/**`, `threat-analysis.tsx`

Done in the Threat Analysis pass (styles under `.ta-*` in `globals.css`; the legacy `.threat-*` rules are removed).

- [x] Eyebrows removed; one `h1` with a side lede (Live Traffic heading pattern), Refresh alerts as an outline `Button`.
- [x] Scope controls on the canvas: time range as `PrismTabs` (24h · 7d · 30d · All); category, endpoint, model source and a custom range in a **Filters** popover (coss `Popover` + `Select`); applied filters (including a time bin chosen on the chart, and the run) are removable chips with **Clear filters**.
- [x] One **scope board** instead of seven boxes: ruled totals (`NumberTicker`: total alerts, detected categories, endpoint unknown with Inspect), the timeline, then the category and endpoint bar lists side by side.
- [x] Timeline: one malicious-tinted bar per bin with its count; three or more empty bins in a row **fold** into a dashed, labelled gap ("3 h · no alerts"), said in the caption and read in full by screen readers. Bars rise once (600ms) and change height (220ms) when the scope changes; the chosen bin gets an ink plate that glides (`layoutId`). Choosing a bin filters everything and lists its alerts as keyboard links. Fig. 1 caption and data table.
- [x] Rankings are bar lists after Tremor BarList in the fixed category slots (endpoints neutral, Endpoint unknown in warning with an icon). Rows are buttons with `aria-pressed`; widths grow on scope change; the selected row carries a gliding ink outline; rows reorder with Motion layout. Fig. 2 / Fig. 3 captions and data tables.
- [x] Alert ledger: one line per alert (time, category swatch + name as the row link, endpoint in mono, confidence, `ModelMark` + mode, short alert ID with full alert and request IDs in a tooltip). Rows that stay glide to their new place, others fade (`AnimatePresence` + `layout="position"`); no arrival highlight, because a filter change is not an arrival. coss `Pagination`.
- [x] Alert detail mirrors Request detail: back link, category heading with its swatch, informational note, ruled summary strip (category, confidence with `Meter`, endpoint, mode), provenance line (model, revision tooltip, provider, model ID, run), then a **Linked request** panel with **View exact stored request** (exact request ID link, unchanged) or the unavailable state. No request text is shown here.

### Testing Lab — `app/testing/page.tsx`, `testing-lab.tsx`, `model-bench.tsx`, `manual-analysis.tsx`, `simulation-mode.tsx`, `bulk-staging.tsx`, `bulk-results.tsx`

Done in the Testing Lab pass (styles under `.tl-*` in `globals.css`; the legacy `.lab-*` rules stay only because Live Traffic, Request detail and Threat Analysis still use some of them).

- [x] Model bench with the dispersion figure replaces the header picker and the duplicate "Selected model" box.
- [x] All buttons on `Button` (`loading` for Analyze request and Analyze CSV); links rendered through `Button render={<Link />}`.
- [x] Analyzing, sample checking and CSV validation use `TextShimmer` / processing `StatusIndicator`, with skeletons in the result area.
- [x] Prediction result: verdict `StatusIndicator`, class, mono confidence estimate with an ink meter, mono duration, model band + name + provenance.
- [x] Simulation and bulk totals use `NumberTicker`; the latest six saved simulation predictions arrive through `AnimatedList` from the confirmed live stream.
- [x] One simulation transport bar (state, rate stepper, morphing primary action, Stop) with unchanged run, recovery and interruption behaviour.
- [x] Replace-sample confirmation on `AlertDialog` (focus on Keep current text; Replace returns focus to the editor).
- [x] Request editor and CSV example in `{typography.code}` as plain text; reactive CSV drop zone; bulk results as count strip, observed vs reference-labeled evaluation side by side, row table below.

### Model Benchmark — `app/benchmark/page.tsx`, `benchmark-dashboard.tsx`

Done in the Model Benchmark pass (new styles under `.bm-*` in `globals.css`; the `.benchmark-*` figure-plate rules remain for shared atoms, tables, matrix and folds).

- [x] No eyebrows; one `h1` with a side lede (Overview heading pattern) and the page evidence status. The one-line bundle strip keeps **Provenance** (coss `Collapsible`) and **Check evidence again** above the recommendation.
- [x] Sticky section links (`.benchmark-section-nav`) use `PrismTabs` styling with a gliding ink underline and keep their anchors.
- [x] Validation (white panel, "Validation split" badge): the verdict leads ("Decision Tree is recommended", band swatch), a large mono validation macro F1 that counts up once (`NumberTicker`, stored precision, "N/A" never animates) with averaging, scale and margin to the runner-up in words, then Fig. 1 — a ranked horizontal Recharts bar chart (after shadcn bar charts) in the model bands, the recommended bar at full strength. The exact table below has rank, macro F1, FPR, attack recall and latency with units. A withheld recommendation hides the chart and explains why.
- [x] Held-out test sits on the Overview ruled plate (3px double hairline, canvas tone, "Held-out test" badge). Fig. 2 is one dot plot of all seven metrics (accuracy, averaged precision/recall/F1, weighted F1, then attack FPR and FNR under a dashed "lower is better" divider) with circle / square / triangle markers; one exact table follows, each model cell carrying its evidence status and revision. The per-model cards were removed. Computational cost stays a compact table under it.
- [x] Model details: `ModelBandSwitch` (gliding plate) changes only this section. Fig. 3 confusion matrix uses the matrix buckets; the diagonal is outlined in ink; cells fade in once, largest row share first; pointing at or focusing a cell keeps its row and column lit and dims the rest; arrow keys / Home / End move a roving focus; a line under the grid reads the cell in words. The semantic table stays the accessible companion.
- [x] Experiments: one study at a time under `PrismTabs` (band swatch + short study name + model code), the scorecard (score, setting comparison, Fig. 4+ loss curves that draw in, configuration, downloads) below; the chosen study is kept in `sessionStorage`. "Can these scores be trusted?" and "Local evidence library" are coss `Accordion` folds with one-line summaries.
- [x] Every figure has a mono `PrismFigureCaption` (split, n, units, averaging); evidence-mismatch warnings stay visible.

## Implementation notes

- **Tokens → CSS.** Every colour path flattens to `--prism-color-<path>` (for example `colors.status.malicious` → `--prism-color-status-malicious`, `colors.model.lr` → `--prism-color-model-lr`). Light values live on `:root`, dark on `:root.dark`, both in `web/app/globals.css`. Legacy names (`--prism-color-primary`, `-secondary`, `-tertiary`, `-spectrum-*`, `-accent-*`) still exist and map to ink / body / muted / model / neutral roles so un-redesigned pages follow the new palette. New code should use the role names above.
- **Tailwind 4 / shadcn.** `@theme inline` exposes the aliases: background/foreground = canvas/ink, card = surface-panel, popover = surface-raised, primary = ink, border = hairline, input = control-border, ring = focus ring, radius 6px.
- **Fonts.** Geist and Geist Mono load through `next/font/google` in `web/app/layout.tsx` (fetched at build time, served locally at runtime). The variables `--prism-font-geist` and `--prism-font-geist-mono` sit on `<html>`.
- **Component sources.** Copied into the repo under their MIT licences, with source comments: coss ui (button, badge, select, tooltip, empty, skeleton, spinner, radio group, alert dialog, number field, progress, popover, toggle, toggle group, pagination, scroll area), Magic UI (number ticker, animated list, animated theme toggler), Motion Primitives (in view, text shimmer, animated group, text morph, sliding number). The sliding tab indicator follows the Animate UI tabs behaviour but is rebuilt locally. The only animation dependency is `motion`.
- **Page redesign status.** The shell and shared pieces follow this file. Page bodies keep their earlier layouts with the new colours. The [page adoption checklist](#page-adoption-checklist) lists what each page redesign still has to adopt.
