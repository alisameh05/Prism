---
title: Prism Application Experience
status: final
updated: "2026-11-27"
sources:
  - PRD.md
  - DESIGN.md
  - API.md
  - ../Prism_Project_Requirements.pdf
---

# Prism Application Experience

[Navigation](#information-architecture) · [Screen specifications](#screen-specifications) · [Shared states](#state-patterns) · [Accessibility](#accessibility-floor) · [Demo journey](#uj-1-student-demonstrates-prism) · [PRD coverage](#prd-traceability) · [Integration handoff](#ux-decisions-and-integration-handoff)

## Foundation

Prism is a laptop-first, responsive browser application served locally. The student operates it during the demonstration. The evaluator follows the results and opens their supporting evidence. Initial setup installs the application, fonts and assets, trained model bundle, sample traffic, and benchmark evidence. The full demonstration runs with external networking disabled and the local service reachable.

This document supplies the page and interaction specifications described as `SCREENS.md` in the [approved PRD](PRD.md). [DESIGN.md](DESIGN.md) governs visuals, including Prism’s overrides for shadcn/ui and Recharts. Apply its responsive application grid, dark theme, and chart encodings. The two documents govern their respective decisions if a mockup differs. [API.md](API.md) governs model discovery, prediction responses, and model artifact integration.

The five pages support local analysis, inspection, and evaluation. Dataset preparation, training, and mathematical experiments happen in reproducible scripts or notebooks. Model Benchmark presents their outputs and provides a way to find the local evidence.

## Information Architecture

| Surface | Route | Entry and primary outcome |
| --- | --- | --- |
| [Overview](#overview) | `/` | App launch or navigation. Establish local readiness, the selected model, recent activity, and alerts. |
| [Live Traffic & Request History](#live-traffic--request-history) | `/traffic` | Navigation, Overview activity, or Testing Lab. Monitor simulation output, then find persisted predictions across all modes. |
| [Threat Analysis](#threat-analysis) | `/threats` | Navigation or an activity/category/alert link. Understand the distribution of malicious predictions and open the exact request behind an alert. |
| [Testing Lab](#testing-lab) | `/testing` | Navigation or a contextual action. Analyze one request, control a simulation, or analyze a CSV. |
| [Model Benchmark](#model-benchmark) | `/benchmark` | Navigation or Overview’s benchmark link. Compare the three models, inspect the evidence, and explain the recommendation. |
| [Request detail](#request-detail) | `/traffic/requests/:requestId` | History or stream row, alert, or saved Testing Lab result. Inspect one stored request and its prediction. |
| [Alert detail](#alert-detail) | `/threats/alerts/:alertId` | Overview or Threat Analysis alert link. Inspect the detection and open its corresponding request. |

Use the five page names above as the primary navigation, in that order. On desktop, place them in a persistent leading sidebar. Detail routes inherit the parent’s active navigation indicator. The workspace header shows Prism, the selected model and provenance when known, and local service health. While a simulation runs or is paused, the header shows its state and a link to its controls in Testing Lab. Route links carry opaque record or run IDs and preset filters where appropriate. Request text and uploaded content stay out of URLs.

### Navigation and transitions

| Trigger | Destination and state |
| --- | --- |
| Open Prism or select a primary link | Render the destination in the shared shell. Update the page title and current navigation state. On client navigation, move focus to the destination heading. |
| Choose a Testing Lab mode | Show Manual Analysis, Automatic Simulation, or Bulk Analysis in place. Retain the selected model and the other modes’ in-session inputs, runs, and results. A mode link opens that mode with no automatic submission. |
| Follow a summary value, chart selection, or **View all** link | Open the relevant list or filter it in place as specified below. Show the applied scope and a way to clear it. Preserve the originating view on return. |
| Open a request or alert | Navigate to a dedicated detail view. A contextual return link and browser Back restore the originating tab, filters, ordering, page, scroll position, and focus where the originating control is still present. A direct deep link uses the parent list as its return destination. |
| Open the associated request from an alert | Resolve by the alert’s stored request ID, even if the current Traffic filters would exclude it. Return to the alert first, then to its originating list or Overview. |
| Go back, reload, or reconnect | Restore URL-addressable views and any reachable run or saved record. Reload never repeats a submit or starts a job. If an in-session selection can no longer be restored, show the default view and any context needed to recover. |
| Open an unknown route | Show **Page not found** in the shell with **Go to Overview**. A missing record shows the detail-specific state below. |

## Screen Specifications

Each screen applies the shared [component patterns](#component-patterns), [states](#state-patterns), and [accessibility rules](#accessibility-floor).

### Overview

**Purpose and layout.** From top to bottom, show the page heading and readiness summary, the activity range and summary values, the traffic chart and attack distribution, then recent alerts and the measured benchmark snapshot. Activity charts can share a row when legible. Wide charts or alert tables take the full content width.

| Region | Required content and behavior |
| --- | --- |
| Readiness and next action | Show the selected model’s full name, revision, and trained/mock or unavailable state. Show readiness for all three models and whether local sample traffic and matching benchmark evidence are available. **Open Testing Lab** goes to Manual Analysis. An active simulation links to its controls. |
| Observed activity | Show total analyzed requests, predicted legitimate and malicious counts, predicted-malicious share, and mean recorded inference time. Use saved predictions in the displayed range. The share denominator is all successfully classified predictions in that scope. Label the count that contributes to the mean, and show milliseconds. Use **N/A** when a denominator is zero. |
| Traffic and distribution | Plot request volume over time and predicted attack categories by count. Show the time zone, interval, and scope. **View traffic** opens history with the displayed range. Selecting a category opens Threat Analysis with that category and range applied. |
| Recent alerts | Show newest alerts in range with predicted category, timestamp, endpoint when known, and model confidence. Each row opens Alert detail. **View all alerts** opens Threat Analysis with the same range. |
| Measured benchmark | Show the selected model’s matching held-out test macro F1 and accuracy with the split and revision visible. **View benchmark** opens Model Benchmark with that model in view. Activity controls affect observed data only. Missing or mismatched evidence displays its own state. |

**States.** Load readiness, activity, alerts, and benchmark independently. Reading local history successfully with zero saved predictions shows “No requests analyzed yet” and **Open Testing Lab**. An empty range offers **Clear date range**. A populated range with zero malicious predictions shows “No alerts in this range” and a zero alert count. A failed read gives the affected panel **Retry** and preserves the rest of the page. Stale activity displays its last update. A missing benchmark or an unavailable model gives a reason and a route to the relevant screen.

### Live Traffic & Request History

**Purpose and layout.** Place the simulation status and **Open simulation controls** above the **Live Stream** and **Request History** views. Below the selected view’s controls, place the full-width request table, result count, and pagination where applicable. Page navigation opens Request History by default. A simulation’s **View live traffic** link opens Live Stream scoped to that run.

| Region | Required content and behavior |
| --- | --- |
| Live Stream | Show recent saved simulation predictions, newest first, with the run status and model used. Without an explicit run link, show the current or most recent run and identify it. **Pause display** freezes automatic insertion in this view. Predictions and storage continue while the simulation is running. Show the number of new rows waiting. **Resume display** updates the table to the latest rows and keeps the focused row or control stable. Browsing a paused or finished run remains possible. |
| Request History | Search saved request text or endpoint. Filter by date/time range, input mode, model, verdict, and attack category. Show the applied filter values, result count, and **Clear filters**. Newest first by default. Sort by timestamp, confidence, or inference duration and use pagination to keep the result list stable. Apply a changed filter to the first page. Update the persisted list on re-entry or **Refresh history**, including while Live Stream display is paused. |
| Prediction rows | Show timestamp, HTTP method and endpoint where known, verdict, predicted category where applicable, confidence estimate, inference duration in ms, model, and input mode. Mark mock output visibly. Make **View request** a keyboard-reachable link with enough row context in its accessible name. |

**States.** The first read shows table loading. With no active run and no stream data, show **Open simulation controls**. A running simulation with no saved row yet shows “Waiting for first prediction.” A resumed or stopped run shows its actual status and preserves prior rows. Empty history offers **Open Testing Lab**. Zero matches offers **Clear filters** and keeps the query visible. A failed read offers **Retry**. Last-known rows, if shown, display their last successful refresh time. A display pause and a [simulation pause](#automatic-simulation) can coexist and are shown together when both apply.

#### Request detail

**Layout and data.** Show the contextual return link, request heading and timestamp, then the prediction summary above the source request. The summary includes method and endpoint where known, input mode, verdict, predicted class, attack category if applicable, model and immutable revision, trained/mock provenance, confidence estimate, and inference duration in ms. Use the saved values even if the selected model has since changed. Link to **View alert** when the stored malicious prediction has an associated alert. From Alert detail, use **Back to alert** as the return link.

**Evidence controls.** Display the complete stored HTTP request as selectable, read-only plain text. Offer **Wrap lines** to fit the panel. Request text has no active links, markup, or send controls. Endpoint or method parsing failure displays “Unknown” and retains the full evidence. An optional CSV reference label appears separately from the model verdict when it is part of the available evidence.

**States.** Load the record by its ID. A missing record offers **Go to Request History**, with **Back to alert** still available when applicable. A failed read offers **Retry**. If metadata is available while request text cannot be retrieved, keep the metadata and mark the evidence panel unavailable.

### Threat Analysis

**Purpose and layout.** Place scope controls above the summary counts, then show the timeline, category distribution, targeted endpoints, and a full-width alerts list. Counts, charts, and list reflect the same saved alert population and filter scope.

| Region | Required content and behavior |
| --- | --- |
| Scope and totals | Filter by time range, predicted category, and endpoint, including **Endpoint unknown**. Show total alerts, distinct detected categories, and count of alerts with an unknown endpoint. Clearing filters restores the full recorded scope. |
| Timeline | Plot alerts over time with the interval and zone visible. Selecting a bin sets the time filter to that interval and refreshes the counts, charts, and alert list. A clustered point exposes its count and a keyboard-accessible list of constituent alerts. |
| Categories and endpoints | Show ranked counts by predicted category and by known endpoint with a separate unknown count. A chart mark or its corresponding table action applies the same filter. Show the active selection and support clearing it. Keep stable category encodings from DESIGN.md. |
| Security alerts | Newest first with pagination. Show predicted attack category, endpoint where available, analyzed timestamp, confidence estimate, model, and input mode. Each row opens **View alert**. Alerts describe model detections from Manual Analysis, Automatic Simulation, and Bulk Analysis. |

**States.** Initial reads show scoped loading. With no saved predictions, offer **Open Testing Lab**. With saved predictions and zero alert records, show “No alerts have been saved in this scope.” With filters applied and no matches, offer **Clear filters**. A filter including unknown endpoints keeps them in the list and timeline. On a data error show **Retry** and identify any visible counts as last known.

#### Alert detail

Show the return link and an informational alert heading, then category, analyzed timestamp, endpoint when known, confidence estimate, input mode, model/revision and provenance, and the related request summary. The **View request** action opens the exact stored prediction and full request evidence. The alert uses captured values and remains informational. It represents a malicious model prediction even when a reference label is unavailable or disagrees.

While loading, show the alert shell and status. If the alert is missing, offer **Go to Threat Analysis**. If the alert exists and the linked request is unavailable, keep its details visible and explain the missing evidence. Retry a failed read without changing the alert or request ID.

### Testing Lab

**Shared layout and model selection.** Place model selection and readiness above the three modes, then show the selected mode’s inputs, main action, operation status, and results. List **Logistic Regression**, **Decision Tree**, and **Artificial Neural Network** in that order. On the first successful discovery, choose the first ready trained model if there is no prior selection. In configured mock development mode, a ready mock can be the initial selection when no trained model is ready. With no selectable model, show the unavailable entries and keep analysis actions disabled with a visible reason. An explicit selection that becomes unavailable remains visible with its reason and an invitation to choose a ready model. Show **Check model availability** after a startup or artifact issue. Lock the model ID and revision per operation at start. Future selections apply to new work. If the bound revision becomes unavailable, show the run failure using the operation’s original model context.

All three modes submit local request content to the shared inference engine. Every successful classification displays the verdict, predicted class, attack category where applicable, model/revision and provenance, model confidence estimate, and inference duration. A saved result links to Request detail. Each saved malicious prediction produces its linked informational alert.

#### Manual Analysis

1. Show a labeled multiline **HTTP request** editor and helper copy describing raw request content. Include a **Load sample** action for a bundled, sanitized example. If it would overwrite text, show a replace/cancel confirmation. Sample loading does not submit.
2. **Analyze request** checks for nonblank request text. An empty submission focuses the editor and shows the correction beside it. A recoverable validation or analysis failure preserves the entered text and selection. Surface service and model failures beside the action with an appropriate **Retry** or model choice.
3. While processing, maintain the submitted model and text context and prevent a second submit. On success announce the result once, show the result panel below the action, and offer **View saved request** and **View alert** when applicable. If the operator edits the input or changes models after completion, label the displayed result as the previous analysis until a new result is ready.
4. Before the first submit, the empty result region says where the result will appear. If a result is known but persistence fails, show “Prediction complete. Result could not be saved.” Keep the result visible and omit a saved-record link until storage is confirmed.

#### Automatic Simulation

Show the bundled held-out sample source, including that it contains legitimate and malicious samples, the run’s model, **Requests per second**, current run state, and counts of saved predictions and failed samples. Count a prediction as saved after storage confirmation. Failure reasons distinguish inference and storage errors. The speed sets sample scheduling pace. Measured throughput, where shown, has a separate label. Show **View live traffic** and **View saved run requests** once the run has an ID. Each opens the corresponding Traffic view scoped to that run.

| Run state | Controls and visible behavior |
| --- | --- |
| Ready | **Start simulation** starts one run with the selected ready model and speed. Missing or unusable sample data blocks Start with a reason and **Retry sample check**. |
| Starting | Show “Starting simulation…” and prevent duplicate starts. On an uncertain response, check run status before enabling Start again. |
| Running | **Pause simulation**, **Stop simulation**, and speed adjustment. Speed changes apply to future scheduling after confirmation. Keep the effective speed visible. Entering or leaving another page keeps the same run. |
| Pausing / Paused | Pause scheduling and show **Pausing…** until any in-flight request settles. Once paused, show **Resume simulation**, **Stop simulation**, and speed adjustment for the next request. Resume continues the same run from its current position. |
| Stopping / Stopped | Stop scheduling, settle any in-flight request, then show **Stopped** with counts of saved predictions and failed samples. Keep saved requests accessible. **Start new run** is a deliberate action. |
| Completed | On sample exhaustion show **Completed** with final counts and links to the run’s records. A new run requires Start. |
| Interrupted / Failed | Show the reason and known counts. Retain completed predictions and their links. **Check run status** resolves an uncertain connection before enabling a new run. A confirmed terminal failure offers **Start new run** once readiness is restored. |

The simulation controls stay reachable from the shared run status. **Pause display** in [Live Stream](#live-traffic--request-history) freezes that view while scheduling continues. The UI reports real run status after reload. **Start simulation** and **Resume simulation** always require an explicit action.

#### Bulk Analysis

1. Show **Choose CSV**, accepted columns and limits, and a small local example showing a complete request in a quoted cell. The proposed CSV headers are `Full_HTTP_Request` (required) and `Label` (optional). The interface treats request cells as plain text. **Remove file** clears the staged file, validation, and preview.
2. On selection, show the file name and **Validating…**. Reject an unreadable or malformed CSV, a missing request column, a header-only file, or a file above the configured limit. Show the reason with **Choose another file**. If the file parses, show total data rows, usable request rows, rejected rows with record numbers and reasons, and reference-label coverage. Count the header as record 1 and a quoted multiline request as one record. A blank request rejects that row. The run requires at least one usable row. An absent or unrecognized reference label leaves a usable row eligible for prediction and reports why it cannot contribute to evaluation.
3. **Analyze CSV** submits only the usable request rows using the selected model. Show determinate progress when the total is known. Hold the staged file and prevent another batch submission until the operation reaches a confirmed terminal state. Retain the run on internal navigation. If the connection is interrupted, recover by run ID when available and show any completed results.
4. On completion or partial failure, show counts for submitted, predicted, rejected at validation, failed at inference, and saved. Show verdict and category aggregates over successful predictions with their denominator. Present results by original CSV record number with prediction fields, a separate reference label and evaluation status, and **View saved request** where stored. Keep failed rows and reasons inspectable. Provide **View saved batch requests** to open Traffic scoped to the batch. Mark an all-failed attempt explicitly and preserve its input. A deliberate rerun is a new batch.
5. Show a separate **Evaluation on reference-labeled rows** section. Report accuracy, macro F1 with the included classes identified, and per-class reference support for successful predictions with valid mapped reference labels. Display coverage as a count out of successful predictions. With partial coverage, label the metrics **Labeled subset**. With no eligible labels, show “No valid reference labels for evaluation.” Use **N/A** where a metric is undefined for that subset. Reference labels are used after inference.

### Model Benchmark

**Purpose and layout.** Place bundle and evidence status above the recommendation. Provide in-page links to **Comparison**, **Model details**, and **Experiments and evidence**, in that order. Show the dataset revision, bundle ID, model revisions, validation and test split identifiers and sample counts, feature and label schema versions, and measurement conditions. Indicate whether the evidence uses matching trained revisions or development mocks. Show available artifact details alongside any mismatch.

#### Comparison

Compare all three models in each panel. Give validation and held-out test results separate headings and visible split labels.

| Region | Required content and behavior |
| --- | --- |
| Validation recommendation | Name the recommended model ranked by validation macro F1. Show validation macro F1, false-positive rate, attack recall, and inference latency for each model with the measurement conditions. If the top scores tie, show the tied models. If a complete comparable validation result is unavailable, withhold the recommendation and explain why. |
| Held-out test comparison | Use the same frozen test set across all three. Give each model a performance card with accuracy, precision, recall and F1. Show the averaging definitions, explicit macro and weighted F1, FPR and FNR in the comparison. Provide charts and a table with exact values. Define attack FPR and FNR against the legitimate and malicious reference groups. Use **N/A** for an undefined rate. |
| Computational performance | Compare measured training wall time, inference latency, throughput, and model size with units. Show hardware, sample and timing protocol, what each timing includes, and recorded peak memory where available. Label training-cohort size and its measured budget context. |

#### Model details

Use a detail selector for the three classifiers. It changes the focused benchmark evidence while the comparison above and the Testing Lab selection stay in their existing states. Show per-class precision, recall, F1 and support, then an actual-by-predicted confusion matrix with counts and row shares. Provide the equivalent accessible table. Use the verified label order and mark zero-support rows **N/A**.

#### Experiments and evidence

Show training and validation loss and learning progress for applicable models. Label each experiment with the variable changed, units, comparison split, and recorded outcomes. Include completed learning-rate, tree-depth, feature-representation, class-weighting, or generalization experiments where supplied.

- **Logistic Regression.** Link cross-entropy, manually derived gradients, probability estimates, gradient descent and L2 evidence.
- **Decision Tree.** Show entropy and information gain, class distributions, depth and complexity, and measured performance in the training-curves position.
- **Artificial Neural Network.** Show the small fully connected architecture, manual forward and backpropagation evidence, convergence, and gradient descent vs. Adam and regularization comparisons.

Show the pinned WAMM source revision, cleaning and duplicate grouping summary, verified source labels and per-class support across the splits, actual split proportions and identifiers, measured training subset and rationale, seed, and shared feature and preprocessing summary. Identify the training-fitted preprocessing reused at runtime. List the local notebooks and scripts, run instructions, and exported results with **Open** or **Download** actions where available. For a missing file, show **Unavailable** and how to restore the evidence locally.

**States.** Load the evidence independently of model discovery. If no benchmark is installed, show “Benchmark results unavailable” and **Check evidence again**. When only some evidence is valid, keep valid measurements and mark each missing section. Withhold a combined ranking or chart when the necessary common split, protocol, or revisions cannot be verified. If evidence and installed models disagree, identify the revisions, label readable evidence with its own provenance, and suppress current-bundle recommendation cues. A missing metric shows “N/A” with the reason. Following an evidence link and returning preserves the focused model and section.

## Voice and Tone

Use short labels that identify the action, data source, or outcome. Place recovery instructions beside the failure. Pair verdicts with a model and label scores as estimates. Use consistent terminology across all modes and records.

| Context | UI wording |
| --- | --- |
| Classification | **Legitimate** is the visible verdict for `normal`. Use **Malicious** alongside its predicted attack category. Use **Unknown** for unavailable request metadata. A failed prediction uses the error state. |
| Inference evidence | **Model confidence estimate**, **Inference duration (ms)**, **Input mode**, and **Model source**. Use **Trained** or **Mock** for the provider. |
| Activity vs evaluation | **Predicted malicious share**, **Validation macro F1**, **Held-out test accuracy**, and **Evaluation on reference-labeled rows**. Show scope and units alongside the value. |
| Recoverable error | “Enter an HTTP request to analyze.” “Decision Tree is unavailable. Choose a ready model or check availability again.” “The local service could not be reached. Start it and retry.” |
| Running and completed | “Running simulation.” “Display paused. 12 new predictions.” “Batch complete. 18 predictions saved. Two rows failed.” Numbers in UI messages come from the confirmed operation state. |

## Component Patterns

| Component | Behavior and design reference |
| --- | --- |
| App navigation and compact menu | Use links with current-page indication, a solid app navigation surface, and `{components.selection}` for persistent selection. The compact menu follows the Mobile menu focus behavior in DESIGN.md. |
| Primary and secondary actions | Use `{components.button-primary}`, `{components.button-secondary}`, and `{components.text-link}` for actions and navigation appropriate to the control. Keep the progress label close to the action and explain disabled prerequisites in readable nearby text. |
| Cards and technical panels | Use `{components.feature-card}`, `{components.chart-panel}`, and `{components.product-frame}` as appropriate. Keep the heading, scope, status, and recovery action inside the affected panel. |
| Model selector, filters, and form fields | Apply `{components.text-input}` and `{colors.control-border}` to the corresponding input roles. Keep visible labels, show active filters, and associate errors and help with their fields. Picker options expose readiness and provenance in text. |
| Mode and view tabs | Implement as an accessible tabs pattern with selected-state treatment from `{components.selection}`. Keep focus on the active tab after selection. Provide an addressable view for links from other pages. |
| Replace-sample confirmation | Use the shared dialog pattern with focus on **Keep current text**. **Replace with sample** updates the editor and returns focus there. Escape or cancel preserves the input. |
| Status, verdict, and progress | Use `{components.status-label}` and the dedicated roles such as `{colors.status.legitimate}`, `{colors.status.malicious}`, `{colors.status.error}`, and `{colors.status.processing}`. Maintain text and icon cues. Apply the processing treatment from DESIGN.md and honor reduced motion. |
| Tables and row links | Use semantic headers, explicit sort buttons and units, result counts, and the selection and table rules in DESIGN.md. Use an explicit link for record navigation, with no requirement to click a row background. |
| Request evidence | Use `{components.code-block}` and `{typography.code}`. Keep text selectable and internally scrollable. Use plain-text rendering and keep wrapping independent of the stored request. |
| Plots and matrices | Use `{components.chart-panel}` and stable series, category, and matrix roles in DESIGN.md. Show a concise summary, exact values, and an equivalent data table with the same filters and accessible actions. |

## State Patterns

| State | Application behavior |
| --- | --- |
| Starting / cold load | Render the shell and page heading first. Mark each pending region busy and display labeled skeletons or a status label. Read independent data independently. Only show a true zero after a successful read. |
| Ready / partial readiness | Keep exploration available while some models, history, samples, or evidence are unavailable. Show the affected resource and recovery action. The final demo is ready when all three trained models, local sample traffic, persistent history, and matching benchmark evidence are available. |
| Empty / filtered empty | Explain the cause that is known. Offer the next action for a new dataset or first run, or a filter reset for zero matches. Keep filter controls and counts accessible. |
| Pending / partial result | Reserve the result region. Report known progress and preserve operation input and selection. Show completed work, failed items, and the denominator when a run partially completes. |
| Invalid input / failed action | Keep user input. Show the actionable field error or operation-level failure. Map `INVALID_INPUT` to the relevant input, `UNKNOWN_MODEL` to refreshed model choices, `MODEL_UNAVAILABLE` to readiness and recovery, and `PREDICTION_FAILED` to a retryable prediction failure. If `INVALID_JSON` occurs, explain that the request could not be submitted without exposing raw content or implementation details. |
| Storage failure or uncertain completion | Distinguish a confirmed prediction from a confirmed saved record. Confirm whether the original operation completed before offering a retry that could duplicate stored results or alerts. Count locally saved activity only after confirmation. |
| Missing, stale, or unverified data | Mark missing evidence **Unavailable**, undefined metrics **N/A**, and last-known data with the last successful update. Offer retry where possible. Give stale or mock data visible provenance wherever displayed, including linked details and aggregate scopes. |
| Offline / local service unreachable | External connectivity is optional after setup. With the local service healthy, all five pages work as usual. If the service becomes unreachable, show **Local service unavailable** and **Retry**. Preserve in-session inputs and recovered results, and suspend dependent actions until status is known. |

## Interaction Primitives

- Use links to navigate, buttons to act, and native fields for text, time range, speed, and file selection where practical. Form submission starts work only after the operator invokes its action. Drag-and-drop can supplement the file picker.
- Keep workflow state across client-side route and mode changes as described in [Navigation and transitions](#navigation-and-transitions). Persist only confirmed predictions and alerts as history. Scope read views independently. Starting a run captures the selected model and data source.
- Default activity and alert views to all recorded dates with a named time zone. Use browser-local time consistently for display. Accessible date/time labels include the full timestamp and zone. Overview drill-downs carry the chosen scope. Filters persist in browser history or page view state. Keep free-text request searches, editor text, and CSV content out of the URL.
- Keep development mock results visibly marked in rows, details, charts, and benchmark evidence. If trained and mock records coexist, allow a model-source filter and show the current scope. Summary and evaluation views default to trained results when both sources are present. An explicit mock view labels its totals **Mock**.
- Expose app-controlled metrics, dates, and recording state in persistent text. Show selection and progress where the action happened. Refresh or streamed data never changes the focused control or opens a detail view by itself.
- For confirmations and the compact navigation sheet, Escape closes the topmost surface and restores focus to its trigger. Use one modal surface at a time. Use browser Back and the contextual return link for routed details.

## Accessibility Floor

- Provide a **Skip to main content** link, named navigation and main landmarks, one page heading, and a logical heading hierarchy. Keep keyboard traversal aligned with the reading order at each width. Follow the focus behavior in [Navigation and transitions](#navigation-and-transitions).
- Use the `{colors.focus.ring}` and `{colors.focus.offset}` treatments. Keep focus visible at sticky headers, within scrolling regions, and when validation errors appear. Retain the system focus outline and non-color state cues in forced-colors mode. Use DESIGN.md contrast targets and 44×44px touch targets.
- For tabs, use arrow keys to move within the tab list, Enter or Space to activate, and Tab to reach the panel. Expose active page, tab, filter, sort, and toggle state programmatically. Ensure the file chooser, speed adjustment, refresh, pause/resume, and all inspection actions work by keyboard and touch.
- Associate visible labels, required fields, errors, and helper text. On failed submission, focus the first invalid field or the error summary for file-level failures. A progress indicator exposes the operation name and value/maximum when known. Use polite announcements for meaningful changes and assertive announcements only for errors requiring immediate attention. Coalesce streaming updates. Pausing the display never suppresses a user-initiated status announcement.
- Include units and averaging definitions in metric labels, text/icon cues for verdicts, and shapes, line styles or direct labels for chart series. Provide exact values and equivalent interactions in accessible tables. Give matrix axes and cells meaningful row/column labels. All information and actions available by hover are also available by focus, touch, or an adjacent control.
- Verify reflow at 200% browser zoom and at narrow widths. Keep wide evidence and tables inside labeled, keyboard-scrollable regions. Under reduced motion use static route transitions and text-backed progress. Keep evidence accessible when chart rendering is simplified or unavailable.

## Responsive & Platform

| Width | Experience |
| --- | --- |
| 1024px and wider | Keep the sidebar expanded. Use two aligned columns where panels can be compared, and full content width for history, detailed timelines and comparison tables. At wide desktop widths, use the available table space. |
| 640px to under 1024px | Replace the sidebar with a menu button in the workspace header that opens the full-screen navigation sheet. Fit two panels only if both remain readable. Put wide plots, tables and request evidence on their own row. |
| Under 640px | Keep the header menu and use a single-column reading order. Wrap filters and actions. Keep the verdict, progress, and primary actions visible. Allow sideways scrolling inside a wide data panel, with names and units available in its accessible companion. |

## Key Flows

### UJ-1. Student demonstrates Prism

Alisa is the student presenting on the demo laptop. The evaluator follows the evidence from a prediction to the comparison.

1. Alisa starts the local service with external networking disabled and opens Overview. She checks that all three models are trained and ready, and that the sample pack and matching benchmark are available.
2. In Testing Lab → Manual Analysis, she selects a model, loads or enters a demonstration request, and analyzes it. She explains the verdict, predicted class, confidence estimate, and inference duration, then opens its saved record.
3. She returns to Testing Lab and starts Automatic Simulation. In Live Traffic & Request History she pauses and resumes the display, inspects a stream record, and uses search and filters in the saved history. She returns to the Lab’s run controls to pause, change speed, resume, and stop the simulation.
4. She opens a recent malicious alert in Overview or Threat Analysis, compares its category and time with the Threat Analysis views, then opens the exact associated request. Back restores the alert and list context.
5. She opens Bulk Analysis, validates a CSV, and reviews row predictions and aggregates. She explains the labeled subset metrics, then shows that an unlabeled run has predictions without label-based evaluation.
6. **Climax.** In Model Benchmark she explains which model validation macro F1 recommends, compares all three on the separate shared held-out test split, and opens the local dataset, training and experiment evidence that supports the comparison.

**Recovery.** If a model or sample bundle is unavailable, Alisa uses the readiness feedback to locate the affected resource. Ready models and independent saved evidence remain accessible. If a file is invalid, she replaces it from the same mode. If an endpoint is unknown or a filter excludes the associated request, the alert still opens the stored record by ID.

### Supporting flow. Evaluator traces a benchmark result

1. Nour, the evaluator, opens Model Benchmark from the Overview snapshot and confirms the measured split and model revisions.
2. Nour inspects a confusion-matrix cell or reads the matching data table, checks support and the actual/predicted labels, and compares the class’s precision, recall and F1 across model detail views.
3. **Climax.** Nour opens the recorded optimizer or regularization experiment and locates the runnable notebook or script and matching exported result. The recorded split, parameters and revision explain the value displayed in Prism.

**Recovery.** A missing experiment or mismatched bundle shows the missing link or incompatible revisions next to the affected evidence. Available benchmark data remain labeled with their own split and model revisions.

## PRD Traceability

| PRD requirement | Screen outcome to verify |
| --- | --- |
| FR-1 · AC-01–02 | [Experiments and evidence](#experiments-and-evidence) shows dataset preparation, split coverage and shared preprocessing provenance. Runtime behavior uses the installed pipeline. |
| FR-2 · AC-03–11 | [Testing Lab](#testing-lab) can use each trained classifier and display the verified multiclass outputs. [Model Benchmark](#model-benchmark) links the independent implementations and evidence for the required mathematics. |
| FR-3 · AC-12–13, AC-20 · SM-1–2 | [Model Benchmark](#model-benchmark) separates validation recommendation from held-out test evaluation, shows computational and classification metrics, and links the reproducible experiments. |
| FR-4 · AC-14–16 | One shared selector serves the three [Testing Lab](#testing-lab) modes. Simulation controls affect the run. Traffic controls affect the display. CSV label coverage gates evaluation. |
| FR-5 · AC-17 | All three modes produce inspectable saved predictions. Each saved malicious prediction links to its informational [alert](#alert-detail), which opens the exact [request](#request-detail). |
| FR-6 · AC-18, AC-22 | All five dashboard pages have required content, controls, transitions, and states. See [Screen Specifications](#screen-specifications) and [Component Patterns](#component-patterns). |
| FR-7 · AC-19, AC-21 · SM-3 | Follow the [demo journey](#uj-1-student-demonstrates-prism) with external networking disabled. Verify trained readiness, complete all three Lab modes, visit all five pages, and open the saved record from an alert. |
| AC-23–25 | Show completed unseen-variation evaluation or additional optimization evidence in [Model Benchmark](#model-benchmark) when supplied. External integration remains optional beyond the five-page demonstration. |

## UX Decisions and Integration Handoff

**[ASSUMPTION]** The sidebar and route layout, initial model selection, mode-specific view state, record drill-downs, filter defaults, and CSV per-row acceptance rules are defaults introduced by this specification. The proposed CSV headers use the names documented in the PRD as the application import convention.

| Integration contract to finalize | What the screens need |
| --- | --- |
| CSV input | Confirm the proposed headers, allowed encoding, row/file limits and reference label mapping. Publish the supported contract and real limits before enabling import. |
| Simulation and batch operations | Define run identifiers and recoverable state, speed limits/default, sample pack coverage and readiness, progress and partial results, plus the actions required for the state transitions above. |
| Persistence and read views | Define saved request/alert IDs, linked writes, confirmation or reconciliation after interrupted actions, run filters, sorting/pagination, and aggregate queries. The published single-prediction API does not yet return saved record IDs. |
| Benchmark evidence | Define the installed metadata and file manifest needed for comparable metrics, artifact availability, and local access to runnable experiments and result files. |

The screen-specific course criteria are grounded in the requirements PDF, pp. 8–12 and 15–19. [Course requirements](../Prism_Project_Requirements.pdf)
