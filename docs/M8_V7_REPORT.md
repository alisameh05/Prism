# m8-v7 report: feature schema v3, calibration and the strict probe gate

**Status.** m8-v7 (bundle `prism-wamm-v4`, feature schema 3) is installed under `ML/runs/m8-v7/install` and is now the demo bundle (`release/demo-config.json`). It passes the strict manual-probe gate on every rule, and its held-out rate of normal requests flagged malicious is lower than m8-v5's for all three models. Both were the conditions agreed before the run. It replaces m8-v6, which failed the gate; [that report](M8_V6_REPORT.md) is kept as history.

Prism is a local academic demonstration on the pinned WAMM dataset. Nothing here shows it is production-ready or covers every OWASP vulnerability class.

## 1. Bugs found

| # | Bug | Root cause | File and function | Severity | Fix |
|---|---|---|---|---|---|
| 1 | Normal browser requests count as SQL comments | The `sql_comment` regex has a bare `*/` branch and vocabulary was matched over the whole request, headers included. `Accept: */*;q=0.8` fires it. In the training split it fires on 99–100% of XSS, SSTI, SSRF, code and command rows (the `Accept` header is the only hit in 78–97% of them) and on 1.3% of normal rows. It marks capture sessions, not attacks. | `core/features.py`, `_V2_PATTERNS[2]`, `_extract_v2` | High | v3 matches vocabulary on the payload surface and needs paired or well-placed comment syntax |
| 2 | One PUT request becomes z = +157 | `Preprocessor.fit` z-scores every column including one-hot columns. `method_put` has std 0.0064. Same for `method_delete` (161), `log_xss_tag` (about 70 per hit) and other rare vocabulary. A3 got +2.89 logits toward SQL injection from this alone. | `core/features.py`, `Preprocessor.fit` | High | v3 leaves columns that are all 0/1, or nonzero in under 10% of training rows, unscaled. The rule reads training data only. No method is special-cased. |
| 3 | URL schemes and hosts in headers count as SSRF evidence | The scheme and internal-host patterns ran on every header | `core/features.py`, `_V2_PATTERNS[10]`, `[11]` | Medium (in BN2 it acted through `log_attack_vocab_total`) | `Referer` and `Origin` are scanned without `scheme://authority`; well-formed `Host` and `Accept*` are skipped; the patterns still fire on parameters, cookies and bodies |
| 4 | Weak minority-class F1 | Mostly the dataset: WAMM labels capture sessions, not requests (section 6). Also `template_marker` matched JSON `[[…]]`. | dataset; `core/features.py` | Not fixable by features alone | Paired template markers; generator v2; evidence breakdown report |
| 5 | Narrow, brittle vocabulary | The shell pattern missed `ps`, `hostname`, `uptime`, `printenv` and a lone `&`; `select`, `from`, `where` and `order by` fired on ordinary prose; ` -- ` in prose counted as a SQL comment; no `<#assign` template form; few PHP code calls. The dev probe set exposed these. | `core/features.py` | Medium | Amended v3 patterns. Normal training rows stay at 0.00% for shell, SQL keyword and code patterns (5% sample, 17,304 rows) |
| 6 | Confidence of 1.00 | Decision Tree reports raw leaf frequency, so a pure leaf gives 1.0. On m8-v7 held-out data 91% of its predictions were exactly 1.0. | `core/models/decision_tree.py`, `predict_proba` | Medium | Optional validation-fitted calibration component (section 5) |
| 7 | Logistic Regression underfit (not in the brief) | Two different L2 values gave identical validation scores: the 100-epoch fit was limited by optimisation | `ML/prism_ml/validation_selection.py` | Medium | `longer` (1,000) and `longest` (3,000 epoch) candidates; `longest` won on validation |
| 8 | Probe gate passed false positives (not in the brief) | Normal Set B probes were unchecked and Set A only failed at 0.90 confidence. m8-v5 passed while LR flagged A3 and BN2. | `ML/prism_ml/manual_probes.py`, `evaluate_probe_gate` | Medium | New rule `normal_probes_not_flagged` |

## 2. Changes

| File | Purpose |
|---|---|
| `core/features.py` | Schema v3: payload surface, comment, template, URL, SQL keyword, shell and code patterns, scaling policy. v1 and v2 untouched. |
| `core/contracts.py` | Schema 3 supported and the default for new fits; `BundleManifest.calibration` |
| `core/calibration.py` (new) | Temperature and leaf-smoothing maps, `calibration.json` validation |
| `core/bundle_loader.py` | Optional digest-bound `calibration` manifest component applied inside the three handles. Missing, malformed or tampered calibration fails the bundle. |
| `core/models/decision_tree.py` | Optional `smoothing` argument (default 0, unchanged behaviour) |
| `ML/prism_ml/calibration.py` (new) | `fit-calibration` (validation only) and `report-calibration-held-out` (reporting only) |
| `ML/prism_ml/payload_evidence.py` (new) | `report-evidence-breakdown` (reporting only) |
| `ML/prism_ml/augmentation.py` | Generator v2: session header profile on attack and benign rows |
| `ML/prism_ml/validation_selection.py` | `logistic_regression/longer` and `/longest` candidates |
| `ML/prism_ml/manual_probes.py`, `__main__.py` | Strict normal-probe rule; `score-dev-probes`; calibration and report commands |
| `ML/prism_ml/bundle_export.py`, `parity_fixtures.py`, `offline_installation.py` | Carry calibration through export, parity fixtures and install |
| `ML/probes/dev_probes_v1.json` (new) | 36 independent requests for diagnosis and configuration choice (section 4) |
| `ML/retrain_v3.ps1` (new) | The pipeline |
| `core/tests/test_features_v3.py`, `backend/tests/test_calibration_bundle.py`, `ML/tests/test_calibration.py`, `test_payload_evidence.py` (new); other tests updated | Regression and acceptance tests |
| `release/demo-config.json`, `backend/tests/test_release_config.py` | Demo points at `ML/runs/m8-v7/install` |
| `docs/API.md`, `ML/README.md`, `docs/test.md` | Schema 3, calibration component, retraining notes; test-pack results regenerated from m8-v7 |

Three test fixtures changed because v3 no longer centres binary columns: the zero-variance test now fits schema 2, the b6 fixture keeps its exact logits through explicit weights and bias, and the selection tests count the extra LR candidates.

## 3. Manual probes: before and after

LF shown; CRLF gives identical verdicts in every run. Each cell lists Logistic Regression / Decision Tree / ANN. `OK` means the expected class; otherwise the predicted class. Numbers are the model's own score, calibrated in m8-v6 and m8-v7.

| Probe | Expected | m8-v5 | m8-v6 (superseded) | m8-v7 |
|---|---|---|---|---|
| A1 | normal | OK 0.82 / OK 1.00 / OK 1.00 | OK 0.96 / OK 1.00 / OK 1.00 | OK 0.95 / OK 1.00 / OK 1.00 |
| A2 | normal | OK 0.64 / OK 1.00 / OK 1.00 | OK 0.93 / OK 1.00 / OK 1.00 | OK 0.94 / OK 1.00 / OK 0.99 |
| A3 | normal | sql_injection 0.26 / OK 1.00 / OK 1.00 | OK 0.93 / OK 0.91 / OK 1.00 | OK 0.94 / OK 0.89 / OK 0.95 |
| A4 | sql_injection | OK 0.93 / OK 0.58 / OK 0.95 | OK 0.74 / command_injection 0.48 / OK 1.00 | OK 0.87 / OK 1.00 / OK 1.00 |
| A5 | sql_injection | OK 0.88 / OK 1.00 / OK 1.00 | OK 1.00 / OK 1.00 / OK 1.00 | OK 0.99 / OK 1.00 / OK 1.00 |
| A6 | cross_site_scripting | OK 1.00 / OK 1.00 / OK 1.00 | OK 0.40 / OK 1.00 / OK 1.00 | OK 0.72 / OK 1.00 / OK 1.00 |
| A7 | path_traversal | OK 0.83 / OK 1.00 / OK 1.00 | OK 0.75 / OK 1.00 / OK 1.00 | OK 0.91 / OK 1.00 / OK 1.00 |
| A8 | os_command_injection/command_injection | OK 0.70 / OK 1.00 / OK 1.00 | normal 0.29 / normal 0.97 / OK 1.00 | OK 0.68 / OK 1.00 / OK 1.00 |
| BN1 | normal | OK 0.51 / OK 1.00 / OK 1.00 | OK 0.98 / OK 1.00 / OK 1.00 | OK 0.98 / OK 1.00 / OK 1.00 |
| BN2 | normal | sql_injection 0.26 / OK 1.00 / OK 1.00 | OK 0.97 / OK 1.00 / OK 1.00 | OK 0.98 / OK 1.00 / OK 1.00 |
| BA1 | sql_injection | OK 0.96 / OK 1.00 / OK 1.00 | OK 1.00 / OK 1.00 / OK 1.00 | OK 1.00 / OK 1.00 / OK 1.00 |
| BA2 | sql_injection | OK 0.97 / OK 1.00 / OK 1.00 | OK 1.00 / OK 1.00 / OK 1.00 | OK 1.00 / OK 1.00 / OK 1.00 |
| BA3 | path_traversal | OK 0.89 / OK 1.00 / OK 1.00 | OK 0.90 / OK 1.00 / OK 1.00 | OK 0.96 / OK 1.00 / OK 1.00 |
| BA4 | cross_site_scripting | OK 1.00 / OK 1.00 / OK 1.00 | OK 0.76 / OK 1.00 / OK 1.00 | OK 0.95 / OK 1.00 / OK 1.00 |
| BA5 | os_command_injection | OK 0.43 / OK 1.00 / OK 1.00 | normal 0.34 / OK 1.00 / OK 1.00 | OK 0.42 / OK 0.99 / OK 1.00 |
| BA6 | server_side_template_injection | OK 0.19 / OK 1.00 / OK 1.00 | OK 0.39 / OK 1.00 / OK 1.00 | OK 0.85 / OK 1.00 / OK 1.00 |

**Gate, m8-v7:** all six rules pass, including `normal_probes_not_flagged`. m8-v5 fails that rule on A3 and BN2 (it passed the older rules). A3, BN1 and BN2, the three cases named in the brief, are normal for all three models in both line endings. A8 and BA5, which m8-v6 missed, are correct for all three models. In fact all 16 probes are correct for all 3 models (48 of 48), in both line endings. These 16 requests are not held-out data, and the vocabulary was not tuned against them, but A8 and BA5 are the probes whose failure started this round, so I cannot call the result untouched by it.

## 4. Dev probe set (diagnosis only, and why its m8-v7 score proves little)

After m8-v6 failed on A8 and BA5, I wrote 36 further requests (14 normal, 22 attacks across every class and placement) in `ML/probes/dev_probes_v1.json`. Their payloads are checked against the generated rows by a test, and they were never used for training, validation, held-out scoring or the gate. Attacks flagged / exact class / normal flagged, per model:

| Run | LR | DT | ANN |
|---|---|---|---|
| m8-v5 | 19 / 17 / 5 of 14 | 18 / 16 / 3 of 14 | 20 / 17 / 3 of 14 |
| m8-v6 | 11 / 9 / 3 of 14 | 16 / 16 / 1 of 14 | 18 / 18 / 2 of 14 |
| m8-v7 | 19 / 17 / 0 of 14 | 22 / 22 / 0 of 14 | 22 / 22 / 0 of 14 |

This showed the OS-command misses were systematic (the Decision Tree and ANN missed all four dev OS-command cases in m8-v5 and m8-v6), which led to the vocabulary fixes in bug 5.

**The m8-v7 dev score is not independent evidence.** I read the dev misses and then wrote the patterns that fix them (`ps`, `hostname`, `uptime`, `<#assign`, `create_function`, the prose rules). It is in-sample for those choices. The generalisation evidence is the acceptance probes and the held-out split, neither of which I tuned against. I had planned to compare two generator sizes by dev score. I skipped that: the dev score was already contaminated, and choosing between configs on 36 requests would have overfit it further. Config A (3,000 generated rows per class) is the only config trained.

## 5. Calibration (fitted on validation only)

Parameters: Logistic Regression temperature 0.972, ANN temperature 1.124, Decision Tree leaf pseudo-count 0.214. Predicted classes are unchanged by construction, and `fit-calibration` refuses to publish otherwise.

| Model | Validation ECE | Held-out ECE (report only) | Held-out NLL | Held-out predictions at exactly 1.0 |
|---|---|---|---|---|
| Logistic Regression | 0.0193 → 0.0172 | 0.0205 → 0.0181 | 0.203 → 0.202 | 0.0% → 0.0% |
| Decision Tree | 0.0049 → 0.0023 | 0.0057 → 0.0027 | 2.897 → 0.048 | 91.3% → 0.0% |
| ANN | 0.0019 → 0.0022 | 0.0018 → 0.0021 | 0.040 → 0.039 | 0.7% → 0.4% |

The ANN was already well calibrated on this data, so calibration slightly worsens its ECE; it is installed for consistency. The tree's raw leaf frequencies were the real problem: held-out log-loss falls from 2.90 to 0.05. **Calibration does not make a score a guarantee.** Validation and held-out come from the same capture sessions, so these numbers describe familiar traffic. The calibrated tree still reports 1.00 on most hand-written probes. The dashboard keeps the term "confidence estimate", and the manual-analysis result now says it does not guarantee the verdict is correct (that edit is uncommitted, see section 7).

## 6. Benchmark: m8-v5 against m8-v7 (frozen configuration, held-out scored once)

### Held-out metrics (test split, 105,700 rows)

| Model | Run | Accuracy | Macro precision | Macro recall | Macro F1 | Normal flagged malicious | Malicious classed normal | Mean latency (ms) |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Logistic Regression | m8-v5 | 0.8746 | 0.547 | 0.466 | 0.4546 | 14.91% | 0.69% | 0.83 |
| Logistic Regression | m8-v7 | 0.9455 | 0.498 | 0.463 | 0.4672 | 4.27% | 2.21% | 1.36 |
| Decision Tree | m8-v5 | 0.9839 | 0.780 | 0.743 | 0.7500 | 0.91% | 0.39% | 0.83 |
| Decision Tree | m8-v7 | 0.9868 | 0.758 | 0.778 | 0.7639 | 0.66% | 0.34% | 1.37 |
| ANN | m8-v5 | 0.9860 | 0.775 | 0.733 | 0.7482 | 0.35% | 0.34% | 0.82 |
| ANN | m8-v7 | 0.9864 | 0.783 | 0.724 | 0.7427 | 0.30% | 0.37% | 1.36 |

### Validation macro F1 of the frozen winners

| Model | m8-v5 winner | m8-v5 | m8-v6 winner | m8-v6 |
|---|---|---:|---|---:|
| Logistic Regression | baseline | 0.4545 | longest | 0.4707 |
| Decision Tree | deepest | 0.7725 | deepest | 0.7494 |
| ANN | baseline | 0.7559 | baseline | 0.7394 |

### Per-class precision / recall / F1 (held-out)

**Logistic Regression**

| Class | Support | m8-v5 P / R / F1 | m8-v6 P / R / F1 |
|---|---:|---|---|
| normal | 74027 | 0.997 / 0.851 / 0.918 | 0.990 / 0.957 / 0.973 |
| code_injection | 180 | 0.579 / 0.061 / 0.111 | 0.345 / 0.217 / 0.266 |
| command_injection | 390 | n/a / 0.000 / 0.000 | 0.111 / 0.005 / 0.010 |
| cross_site_scripting | 434 | 0.676 / 0.115 / 0.197 | 0.056 / 0.014 / 0.022 |
| os_command_injection | 5417 | 0.680 / 0.957 / 0.796 | 0.793 / 0.938 / 0.860 |
| path_traversal | 2658 | 0.965 / 0.904 / 0.933 | 0.996 / 0.903 / 0.948 |
| server_side_request_forgery | 397 | 0.347 / 0.315 / 0.330 | 0.291 / 0.134 / 0.183 |
| server_side_template_injection | 284 | 0.000 / 0.000 / 0.000 | 0.029 / 0.018 / 0.022 |
| sql_injection | 21913 | 0.681 / 0.989 / 0.807 | 0.869 / 0.981 / 0.921 |

**Decision Tree**

| Class | Support | m8-v5 P / R / F1 | m8-v6 P / R / F1 |
|---|---:|---|---|
| normal | 74027 | 0.998 / 0.991 / 0.995 | 0.999 / 0.993 / 0.996 |
| code_injection | 180 | 0.655 / 0.739 / 0.695 | 0.599 / 0.789 / 0.681 |
| command_injection | 390 | 0.540 / 0.710 / 0.614 | 0.590 / 0.628 / 0.609 |
| cross_site_scripting | 434 | 0.590 / 0.341 / 0.432 | 0.503 / 0.357 / 0.418 |
| os_command_injection | 5417 | 0.932 / 0.983 / 0.957 | 0.979 / 0.986 / 0.983 |
| path_traversal | 2658 | 0.938 / 0.962 / 0.950 | 0.897 / 0.960 / 0.927 |
| server_side_request_forgery | 397 | 0.736 / 0.625 / 0.676 | 0.805 / 0.698 / 0.748 |
| server_side_template_injection | 284 | 0.649 / 0.338 / 0.444 | 0.460 / 0.595 / 0.519 |
| sql_injection | 21913 | 0.979 / 0.998 / 0.988 | 0.991 / 0.999 / 0.995 |

**ANN**

| Class | Support | m8-v5 P / R / F1 | m8-v6 P / R / F1 |
|---|---:|---|---|
| normal | 74027 | 0.999 / 0.997 / 0.998 | 0.998 / 0.997 / 0.998 |
| code_injection | 180 | 0.601 / 0.678 / 0.637 | 0.653 / 0.689 / 0.670 |
| command_injection | 390 | 0.439 / 0.500 / 0.468 | 0.518 / 0.403 / 0.453 |
| cross_site_scripting | 434 | 0.610 / 0.382 / 0.470 | 0.660 / 0.300 / 0.412 |
| os_command_injection | 5417 | 0.953 / 0.986 / 0.969 | 0.959 / 0.989 / 0.974 |
| path_traversal | 2658 | 0.959 / 0.947 / 0.953 | 0.959 / 0.945 / 0.952 |
| server_side_request_forgery | 397 | 0.826 / 0.584 / 0.684 | 0.784 / 0.559 / 0.653 |
| server_side_template_injection | 284 | 0.611 / 0.532 / 0.569 | 0.538 / 0.644 / 0.587 |
| sql_injection | 21913 | 0.981 / 0.992 / 0.986 | 0.978 / 0.994 / 0.986 |

### Confusion matrices, m8-v6 held-out (rows actual, columns predicted)

**Logistic Regression**

| actual \ predicted | normal | code | cmd | xss | os_cmd | path | ssrf | ssti | sqli |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| normal | 70864 | 49 | 0 | 25 | 378 | 8 | 119 | 161 | 2423 |
| code | 16 | 39 | 0 | 1 | 44 | 0 | 0 | 1 | 79 |
| cmd | 4 | 4 | 2 | 0 | 134 | 0 | 0 | 0 | 246 |
| xss | 42 | 5 | 9 | 6 | 293 | 1 | 2 | 0 | 76 |
| os_cmd | 103 | 1 | 0 | 6 | 5079 | 0 | 1 | 2 | 225 |
| path | 198 | 1 | 0 | 1 | 35 | 2401 | 6 | 0 | 16 |
| ssrf | 33 | 1 | 0 | 66 | 164 | 0 | 53 | 4 | 76 |
| ssti | 3 | 0 | 7 | 2 | 169 | 0 | 0 | 5 | 98 |
| sqli | 301 | 13 | 0 | 1 | 105 | 0 | 1 | 2 | 21490 |

**Decision Tree**

| actual \ predicted | normal | code | cmd | xss | os_cmd | path | ssrf | ssti | sqli |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| normal | 73539 | 22 | 24 | 10 | 55 | 264 | 10 | 43 | 60 |
| code | 8 | 142 | 11 | 0 | 1 | 3 | 12 | 0 | 3 |
| cmd | 0 | 5 | 245 | 42 | 2 | 3 | 8 | 30 | 55 |
| xss | 16 | 45 | 64 | 155 | 11 | 8 | 10 | 94 | 31 |
| os_cmd | 7 | 0 | 8 | 12 | 5341 | 5 | 17 | 12 | 15 |
| path | 69 | 13 | 11 | 1 | 5 | 2552 | 6 | 0 | 1 |
| ssrf | 3 | 8 | 1 | 32 | 28 | 10 | 277 | 13 | 25 |
| ssti | 1 | 2 | 47 | 50 | 3 | 1 | 1 | 169 | 10 |
| sqli | 4 | 0 | 4 | 6 | 9 | 0 | 3 | 6 | 21881 |

**ANN**

| actual \ predicted | normal | code | cmd | xss | os_cmd | path | ssrf | ssti | sqli |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| normal | 73803 | 5 | 12 | 4 | 50 | 56 | 14 | 29 | 54 |
| code | 0 | 124 | 3 | 5 | 6 | 22 | 18 | 2 | 0 |
| cmd | 0 | 7 | 157 | 5 | 7 | 10 | 9 | 11 | 184 |
| xss | 2 | 29 | 9 | 130 | 36 | 13 | 10 | 98 | 107 |
| os_cmd | 5 | 0 | 3 | 3 | 5356 | 2 | 4 | 9 | 35 |
| path | 99 | 19 | 3 | 3 | 14 | 2513 | 6 | 0 | 1 |
| ssrf | 7 | 4 | 2 | 4 | 87 | 4 | 222 | 6 | 61 |
| ssti | 1 | 2 | 2 | 43 | 8 | 0 | 0 | 183 | 45 |
| sqli | 3 | 0 | 112 | 0 | 20 | 0 | 0 | 2 | 21776 |


Latency is feature extraction plus prediction on 256 test rows. It rose from about 0.83 ms to about 1.36 ms mean for all three models, because v3 parses the request into a payload surface before matching.

### What changed and what did not
- **Normal requests flagged malicious** fell for every model: Logistic Regression 14.91% → 4.27%, Decision Tree 0.91% → 0.66%, ANN 0.35% → 0.30% (259 → 224 of 74,027).
- **Macro F1** rose for Logistic Regression (0.455 → 0.467) and the Decision Tree (0.750 → 0.764) and fell slightly for the ANN (0.748 → 0.743). Validation macro F1 of the DT and ANN winners also fell (0.7725 → 0.7494 and 0.7559 → 0.7394): part of their old score came from session fingerprints that v3 no longer feeds them. That was an accepted trade-off.
- **Malicious requests classed normal** rose for Logistic Regression (0.69% → 2.21%): with the `Accept` shortcut gone it flags less indiscriminately, so it also misses more.
- **Minority classes did not improve.** ANN F1: XSS 0.47 → 0.41, SSRF 0.68 → 0.65, SSTI 0.57 → 0.59, command injection 0.47 → 0.45, code injection 0.64 → 0.67. The brief asked for improvement here and I did not deliver it, for the reason below.

### Why minority-class F1 is capped (`reports/evidence/evidence_breakdown.json`)
WAMM labels capture sessions, not requests. Share of held-out rows with no payload evidence (any v3 vocabulary group except `url_scheme`) and ANN recall on them, m8-v7:

| Class | Rows with no payload evidence | Recall without | Recall with |
|---|---:|---:|---:|
| cross_site_scripting | 85.3% | 0.30 | 0.31 |
| server_side_request_forgery | 99.0% | 0.56 | 0.25 |
| server_side_template_injection | 62.0% | 0.44 | 0.97 |
| command_injection | 40.0% | 0.12 | 0.59 |
| code_injection | 48.3% | 0.48 | 0.88 |
| os_command_injection | 58.1% | 0.98 | 1.00 |

OS-command rows with no payload are still recalled at 98%: the models recognise the capture session, not the attack. The percentages are a regex estimate, supported by hand inspection of sample rows (sign-in and ad-auction requests); the broader v3 vocabulary moves some rows between the groups, so they are not comparable with the m8-v6 report's figures. Held-out rows share capture sessions with training, so held-out scores overstate how the models treat hand-written requests.

## 7. Remaining limitations

1. **Minority classes** remain weak and are limited by session labelling (section 6). `command_injection` has no distinct payload convention in WAMM: its rows carry SQL-style tautologies.
2. **Logistic Regression** is still the weakest model (held-out macro F1 0.467) and on the dev set misses D-O02, D-I02 and D-C01. It is a linear model over 54 features.
3. **Probe coverage is small.** 16 acceptance probes and a dev set that is in-sample for the vocabulary. A larger independently written probe set would be the next real test of generalisation.
4. **Calibration** reflects validation data from familiar sessions only (section 5). The calibrated Decision Tree still reports 1.00 on most hand-written attacks.
5. **Uncommitted web change.** `web/components/prism/manual-analysis.tsx` carries a one-line caveat under the score. It is not committed because neighbouring web files contain your earlier uncommitted work.
6. **Not run:** `verify-served-installation` (needs an M7 qualification receipt for this generation), the web test suite, and a browser pass through the dashboard. Parity between manual, simulation and bulk is covered by the backend tests, the install parity fixtures, and a direct check that `run_inference` on the installed bundle matches the probe scorer on all 48 probe and model pairs.
7. **Compatibility.** With the new code, the installed m8-v5 (schema 2, no calibration) gives identical probe verdicts, class and confidence, for all 32 probe rows and three models. m8-v6 is superseded: v3 was amended before release, so an m8-v6 bundle would no longer reproduce its own parity fixtures.
8. Other docs that describe the m8-v5 run (`docs/explaiantion.md`, `docs/presentation/`) were not changed.

## 8. Tests run

Run on the final code, after the vocabulary amendment and the demo switch (the uncommitted `manual-analysis.tsx` caveat does not affect them):

| Suite | Command | Result |
|---|---|---|
| Core | `unittest discover -s core/tests -t .` | 62 tests, OK |
| Backend | `unittest discover -s backend/tests -t .` | 294 tests, OK (1 skipped) |
| ML | `unittest discover -s tests` from `ML/` | 172 tests, OK |

Also run on real artifacts: the full m8-v7 pipeline (`fit-calibration`, `install-offline`, which runs parity fixtures, sample-pack and benchmark-identity checks, then `score-manual-probes` and `score-dev-probes`); the shared-inference check against the installed bundle; the m8-v5 compatibility check in section 7; and a smoke install of m8-v5 with a calibration component. Not run: the web test suite and a browser pass (section 7).

## 9. Reproduce

Run from the repository root in PowerShell. Each stage skips when its output exists. Never pass `-ReuseFrom` a schema 2 run.

```powershell
# Retrain, fit calibration (validation only), score held-out once, install, score probes (about 3.5 hours)
pwsh ML/retrain_v3.ps1 -Run runs/m8-v7 -BundleId prism-wamm-v4 -SyntheticRowsPerClass 3000
```

```powershell
# Individual stages, from ML/ (ids come from each stage's output)
cd ML; $env:PYTHONPATH='..'
..\.venv\Scripts\python.exe -m prism_ml select-validation-winners --inputs-dir runs/m8-v7/inputs --inputs-id <inputs-id> --split-dir runs/m2-115-split-a --selected-dir runs/m8-v7/budget/selected --output-dir runs/m8-v7/selection --synthetic-rows-per-class 3000
..\.venv\Scripts\python.exe -m prism_ml fit-calibration --inputs-dir runs/m8-v7/inputs --inputs-id <inputs-id> --freeze-dir runs/m8-v7/selection --freeze-id <freeze-id> --output-dir runs/m8-v7/calibration
..\.venv\Scripts\python.exe -m prism_ml score-held-out --freeze-dir runs/m8-v7/selection --freeze-id <freeze-id> --handoff-dir data/processed/m1-88-a --split-dir runs/m2-115-split-a --selected-dir runs/m8-v7/budget/selected --output-dir runs/m8-v7/held-out
```

```powershell
# Probes on an installed bundle: acceptance gate, then the dev set
cd ML; $env:PYTHONPATH='..'
..\.venv\Scripts\python.exe -m prism_ml score-manual-probes --bundle-dir runs/m8-v7/install/generations/<generation>/bundle_v1 --output runs/m8-v7/manual_probes.json
..\.venv\Scripts\python.exe -m prism_ml score-dev-probes --bundle-dir runs/m8-v7/install/generations/<generation>/bundle_v1 --output runs/m8-v7/dev_probes.json
```

```powershell
# Full test suite
.\.venv\Scripts\python.exe -m unittest discover -s core/tests -t .
.\.venv\Scripts\python.exe -m unittest discover -s backend/tests -t .
cd ML; $env:PYTHONPATH='..'; ..\.venv\Scripts\python.exe -m unittest discover -s tests
```

The install step is part of `retrain_v3.ps1` (`install-offline` with `--calibration-dir` and `--calibration-id`). To use a bundle, set `install_dir` in `release/demo-config.json` and update the path asserted in `backend/tests/test_release_config.py`.
