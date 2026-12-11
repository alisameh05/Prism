---
title: "Prism Product Requirements Document"
template: prd
version: "1.1.0"
status: final
created: "2026-11-27"
updated: "2026-11-27"
---

# Prism Product Requirements Document

## Table of Contents

- [Document purpose](#document-purpose) — source and intended use
- [Vision](#vision) — academic demonstration and schedule
- [MVP scope](#mvp-scope) — mandatory and optional source criteria
- [Success metrics](#success-metrics) — SM-1 through SM-3
- [Users and journeys](#users-and-journeys) — UJ-1 student demonstration
- [Glossary](#glossary) — inference, simulation and benchmark
- [Features and requirements](#features-and-requirements) — FR-1 through FR-7
- [Rules](#rules) — RULE-1 through RULE-7
- [Non-goals](#non-goals) — production deployment and prevention
- [Quality and constraints](#quality-and-constraints) — local execution and defensible results
- [AI behavior and evaluation](#ai-behavior-and-evaluation) — dataset and model evidence
- [Experience and platform](#experience-and-platform) — five dashboard pages
- [Stakeholders, risks and rollout](#stakeholders-risks-and-rollout) — parallel delivery and integration
- [Resolved decisions](#resolved-decisions) — dataset, model selection and integration

## Document purpose

The student and application workstream use this PRD to agree what to build and what must be shown for course acceptance. Prism is the product name. The [project requirements PDF](../Prism_Project_Requirements.pdf), titled *API Guardian* on the cover, is the source for academic and release scope. The [Prism design system](DESIGN.md) governs the dashboard.

## Vision

The student can show how three independently implemented models learn to classify HTTP request text, demonstrate the mathematics behind each model and explain the trade-offs shown by a common benchmark. A local dashboard makes the workflow visible through request analysis, simulated traffic, alerts and benchmark results.

The source names December 12, 2026 as the submission deadline for Introduction to Artificial Intelligence and Mathematical Foundations. The demonstration is designed to run on a laptop. (PDF pp. 1, 3, 17–19)

## MVP scope

Keep the source priorities for the December 12 submission. AC-01 through AC-22 are mandatory. Evaluating previously unseen variations is recommended under AC-23. Additional optimization work is optional under AC-24. External integration is optional under AC-25 and may be considered once the core is complete ahead of schedule. (PDF pp. 18–19)

If measured laptop constraints make full WAMM v2 training impractical, a documented representative subset can support the final benchmark. Include every verified class and use the same held-out test split for all three models. Record the constraint, selection procedure, per-class counts and held-out split identifier. (FR-1–FR-3)

## Success metrics

- **SM-1.** Compare the three models on the same reserved test data. Rank the recommendation by validation macro F1. Alongside it, show false-positive rate, attack recall and inference latency measured on the validation set, and record the measurement conditions. Label the held-out test results separately. The submission has no fixed numeric threshold before the baseline. (FR-2, FR-3, FR-6)
- **SM-2.** Deliver reusable Python modules and runnable companion Jupyter notebooks in every ML phase (M1–M7). Demonstrate the required mathematics using those modules and export the experiment results. Model Benchmark summarizes the optimizer and regularization comparisons and other completed experiments. (FR-2, FR-3, FR-6)
- **SM-3.** With networking disabled after one-time setup, complete all three analysis modes and verify all five page outcomes. Find a saved malicious prediction in history and confirm that its alert opens the corresponding request. Use the exported trained models throughout. (FR-4–FR-7)

## Users and journeys

The student studies, implements, trains and explains the models and operates the dashboard during the demonstration. The application workstream builds the dashboard and detection interface. The course evaluator uses the demonstration and reproducible artifacts to verify the submitted work. (PDF pp. 3, 14–15, 17)

**UJ-1. Student demonstrates Prism.** With the local app running and genuine artifacts loaded, the student selects a trained model and analyzes one request in Testing Lab. They start simulation and inspect a resulting prediction or alert in Live Traffic & Request History or Threat Analysis. They upload a CSV and explain its predictions and any label-based metrics. They finish in Model Benchmark, compare the three models and point to the runnable experiments and exported results that support the comparison. (FR-1–FR-7)

## Glossary

- **Request** means HTTP request content supplied as data to the local detection engine.
- **Prediction** means one model's classification, attack category when applicable and confidence estimate for a request.
- **Simulation** means feeding stored test requests to the local engine as a timed stream.
- **Alert** means an informational record tied to a malicious prediction.
- **Benchmark** means comparison of the three models under common evaluation conditions using labeled data.

## Features and requirements

| ID | Checkable capability | PDF criteria |
| --- | --- | --- |
| FR-1 | The student can load and prepare WAMM data and reuse one feature pipeline across training and runtime inference. Preparation accounts for invalid records, duplicate requests, class imbalance and per-class split coverage. | AC-01–AC-02 |
| FR-2 | The student can train and explain three from-scratch, independent classifiers: Logistic Regression, Decision Tree and a small Artificial Neural Network. Each predicts every verified class in the final multiclass demo. | AC-03–AC-11 |
| FR-3 | The student can compare all three models using the same held-out test set and review classification metrics, computational metrics and documented mathematical experiments. | AC-12–AC-13, AC-20 |
| FR-4 | The student can select a model and analyze one HTTP request manually, run a controllable local stream of stored samples, or upload a CSV for bulk analysis. Each mode uses the shared inference engine. | AC-14–AC-16 |
| FR-5 | The student can search, filter and inspect saved predictions. A malicious prediction in any mode creates an informational alert saved locally and linked to its request. | AC-17 |
| FR-6 | The student can use the features specified for all five dashboard pages in [Experience and platform](#experience-and-platform). All five pages follow the Prism design system. | AC-18, AC-22 |
| FR-7 | After setup, the student can start the application on the demo laptop with the network disabled and complete UJ-1 using the installed trained models, sample data and benchmark results. | AC-19, AC-21 |

The academic evidence for FR-2 and FR-3 comes from working model code and experiments. (PDF pp. 6–9, 18)

- **Logistic Regression** serves as the baseline. Show probability estimates, cross-entropy, manually derived gradients, gradient descent and L2 regularization.
- **Decision Tree** shows entropy and information gain in split selection, class distributions and the effect of complexity limits such as depth. Report complexity and performance instead of epoch loss curves.
- **Artificial Neural Network** shows manual forward and backpropagation, a small fully connected architecture, and comparisons of gradient descent, Adam and regularization. Report training and validation loss where applicable.

Simulation draws both normal and malicious samples from the reserved test data and supports start, pause, resume, stop and speed adjustment. Bulk analysis validates CSV input and reports individual predictions and aggregates. Reference labels, when supplied, enable evaluation of the uploaded requests. History stores the selected model, source, prediction, confidence, inference duration and timestamp for inspection. Alerts show the predicted category, endpoint when available, timestamp, confidence and related request. (PDF pp. 9–11)

## Rules

- **RULE-1.** The student implements the core learning and prediction mathematics using Python and NumPy. Supporting libraries can help with preparation, visualization and verification. (PDF pp. 6–8, 13)
- **RULE-2.** Fit preprocessing on training data and use a consistent feature representation to compare the three models. Keep duplicate and near-duplicate requests from crossing the training and test split. Use validation results for model selection and reserved test data for final evaluation. (PDF pp. 5–6, 9, 14)
- **RULE-3.** Simulation processes stored request content locally. Request content remains local during ordinary use. (PDF pp. 9, 17)
- **RULE-4.** Accuracy and other label-based metrics require reference labels. Live counters describe model predictions, and confidence is a model estimate. (PDF pp. 10, 15)
- **RULE-5.** Development mocks are identified as such. The final demonstration uses genuine trained-model output. (PDF pp. 15, 18)
- **RULE-6.** The running application loads the trained model and preprocessing artifacts, class mapping and benchmark evidence without retraining on startup. (PDF p. 14)
- **RULE-7.** Favor suitable techniques taught in the courses. Advance through completed learning milestones, with binary classification leading to the final multiclass release. (PDF pp. 3–4, 7, 19)

## Non-goals

The submission excludes request blocking, production firewall operation, authentication and roles, cloud deployment, microservices, distributed training, dashboard retraining and advanced deep learning. Dataset and training insights belong within Model Benchmark. Original research, exceeding CyShield's published results and manual UI prototyping are outside the submission scope. (PDF pp. 12, 17–19)

## Quality and constraints

- The demonstrator can start and operate the application on the laptop. Record the hardware and measured training time, inference latency, throughput and model size for reproducibility. The available machine determines practical dataset size and runtime targets. (FR-3, FR-7)
- Record training configuration, random seeds and evaluation procedures. Keep labeled benchmark measurements distinguishable from live counts. Provide clear feedback for invalid requests and files. (FR-3, FR-4, FR-6)
- Use WAMM, synthetic or sanitized request samples in the demonstration. Keep inspectable sample content and prediction records on the demo laptop. The interface treats request content as data during analysis and inspection. (FR-4, FR-5, RULE-3)

## AI behavior and evaluation

The final release presents each model's predicted class, model name, confidence estimate and inference duration. Use the same label mapping across all three models and preserve the original labels during dataset preparation. (PDF pp. 4, 7, 9, 14–15)

The [WAMM publisher documentation](https://github.com/CyShield-Security-R-D/WAMM-Dataset-Repository#3-ds-augmented-v2--recommended) lists nine DS-Augmented-v2 classes, including normal traffic and separate OS Command Injection and Command Injection classes. It documents `Full_HTTP_Request` and `Label` columns. Verify the pinned database artifact and original label values before training.

Report accuracy, precision, recall, F1, macro and weighted F1, false-positive and false-negative rates, per-class performance and confusion matrices. Prioritize comparing gradient descent with Adam, evaluating regularization and explaining neural-network convergence. The source also proposes comparing learning rates, tree depths, feature representations and class weighting. (PDF pp. 8–9)

## Experience and platform

- **Overview** summarizes observed request activity, recent alerts and the selected model. It distinguishes prediction counts from evaluation results.
- **Live Traffic & Request History** combines the incoming simulation stream and searchable prediction history. The student can pause the display and inspect an individual request.
- **Threat Analysis** groups detected threats by category, time and endpoint where known, and links alerts to their requests.
- **Testing Lab** provides manual analysis, controllable simulation and bulk CSV analysis with model selection.
- **Model Benchmark** compares all three classifiers and presents measured performance, computational cost and mathematical experiments.

Use the root design system across all five pages. Page-level layout, interaction states and component specifications belong in `SCREENS.md`. (PDF pp. 10–12, 15–16)

## Stakeholders, risks and rollout

The student owns dataset preparation, mathematical implementation, experiments and evaluation. The application workstream owns the dashboard, backend and local history. Both workstreams own integration and prepare for the December 12 demonstration. (PDF pp. 1, 14–15, 18–19)

Agree on the model input and output contract first. The application team develops against labeled mocks while the student trains and evaluates the models. At integration, check that the same input produces equivalent preprocessing and predictions through the training and application paths. Rehearse with trained artifacts and measured results.

`TRD.md`, `ARCHITECTURE.md`, [API.md](API.md) and `SCREENS.md` carry the technical requirements, architecture, integration contracts and screen details. `DESIGN.md` governs visual design, `AGENTS.md` guides coding agents and `README.md` covers setup, execution and demonstration. (PDF p. 16)

## Resolved decisions

### OQ-9. Dataset and training budget

Use `DS_Augmented_v2.db.xz` from WAMM [revision `2783eab560c4355f5976a57fc2e97a2e6c5c79a1`](https://github.com/CyShield-Security-R-D/WAMM-Dataset-Repository/commit/2783eab560c4355f5976a57fc2e97a2e6c5c79a1), Git blob `c139f63166eaa8337301285f9adf3cbb398660e7`. The student records the local archive's SHA-256, checks its schema and labels, and records class counts after cleaning.

Use an approximately 70/15/15 train, validation and test split after grouping duplicate and near-duplicate requests. Keep each group in one split and verify every class is represented in all three. Record the seed, class counts and split identifiers. Draw the approximately 25,000-row pilot from the training partition, keeping whole groups and every class. Freeze validation and test membership before model selection. (FR-1–FR-3)

On the demo laptop, time one fit per model on the pilot and record wall time and peak memory for the training job. If the pilot fits the budget, grow the training subset in stages. If it exceeds the budget, reduce it while retaining every class and measure again. Use the largest measured common subset for which each model fit stays within 30 minutes and the training job stays within 4 GiB peak RAM. The test split stays fixed. The resulting training row count is a measured outcome. (FR-1–FR-3)

### OQ-10. Model baselines and selection

Start with shared, interpretable features from request text, such as length, method category, header count and character counts. Fit any learned preprocessing on the training partition and export it for inference. Start with L2-regularized softmax, a shallow entropy tree and a fully connected ANN with one hidden layer. Run the required optimizer and regularization experiments and record their configurations. (FR-1–FR-3)

Tune one variable at a time in a small, recorded candidate set, such as L2 strength, tree depth or hidden-layer width. Choose each model's final configuration by validation macro F1 under the agreed resource budget. Use one shared feature representation for the submitted comparison. Freeze that representation, model settings, artifacts and evaluation procedure before measuring test results. Record the winning configurations and training measurements in the reproducible evidence. (FR-2, FR-3, SM-1, SM-2)

### OQ-11. Prediction and artifact contract

Both workstreams use the versioned local JSON API and artifact format defined in [API.md](API.md). Before integration, verify prediction parity between training and the application using shared fixtures. The application stays open when a model bundle cannot load and reports the affected model as unavailable. The final offline demo requires all three genuine models. (FR-4, FR-7, RULE-5, RULE-6)

### OQ-12. Synthetic training rows for placements the dataset lacks

Added for [#256](https://github.com/alisameh05/Prism/issues/256), where hand-written requests with attacks in query strings, bodies, cookies and referers were mostly missed. The pinned WAMM data holds almost no such placements: its non-SQL attack classes come from a few long capture sessions, so models learn capture artifacts. The project owner chose to add generated rows to the **training side only**.

- A deterministic generator in `ML/prism_ml/augmentation.py` writes attack rows for seven attack classes in six placements (query, form, JSON, cookie, referer and path). It pairs them with an equal total of benign rows in the same placements, headers and parameter names, so a wrapper alone cannot identify a class. The recorded seed, counts and digest are in the selection and freeze evidence.
- Synthetic rows are never part of the frozen train, validation or held-out partitions, their counts, the observed counts or the reference-labeled evaluation. Validation selection scores and the final held-out comparison use WAMM rows only. Report the training rows as "pinned subset plus generated rows".
- Payload text is written independently of the manual probes. A test fails if a probe payload string appears in any generated row.
- Keep the class map unchanged. The overlapping `code_injection`, `command_injection` and `server_side_template_injection` labels stay separate. Revisit merging them only with a new decision.
