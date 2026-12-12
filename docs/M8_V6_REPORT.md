> **Superseded.** This is the report for m8-v6, which failed the strict probe gate. The vocabulary was then amended before release and the result is [m8-v7](M8_V7_REPORT.md), now the demo bundle.

# m8-v6 report: feature schema v3, calibration and the strict probe gate

**Status.** The m8-v6 bundle (`prism-wamm-v3`) is built, verified and installed under `ML/runs/m8-v6/install`, but it is **not** the demo bundle. The strict manual-probe gate fails on one rule and the ANN's held-out normal-flagged rate is marginally higher than m8-v5's, so `release/demo-config.json` still points at `ML/runs/m8-v5/install`. Section 6 lists what would have to change.

Prism is a local academic demonstration on the pinned WAMM dataset. Nothing here shows it is production-ready or covers every OWASP vulnerability class.

## 1. Bugs found

| # | Bug | Root cause | File and function | Severity | Fix |
|---|---|---|---|---|---|
| 1 | Normal browser requests count as SQL comments | The `sql_comment` regex has a bare `*/` branch, and vocabulary is matched over the whole request including headers. `Accept: */*;q=0.8` fires it. In the training split it fires on 99–100% of XSS, SSTI, SSRF, code and command rows (the `Accept` header is the only hit in 78–97% of them) and on 1.3% of normal rows. It is a capture-session fingerprint, not evidence. | `core/features.py`, `_V2_PATTERNS[2]`, `_extract_v2` | High | v3 matches vocabulary on the payload surface and needs paired or well-placed comment syntax |
| 2 | One PUT request becomes z = +157 | `Preprocessor.fit` z-scores every column, including one-hot columns. `method_put` has std 0.0064. Same for `method_delete` (161), `log_xss_tag` (about 70 per hit) and other rare vocabulary. A3 got +2.89 logits toward SQL injection from this alone. | `core/features.py`, `Preprocessor.fit` | High | v3 leaves columns that are all 0/1 or nonzero in under 10% of training rows unscaled. The rule reads training data only. No method is special-cased. |
| 3 | URL schemes and hosts in headers count as SSRF evidence | The scheme and internal-host patterns ran on every header, so `Referer: http://…` and `Host: localhost` fired. | `core/features.py`, `_V2_PATTERNS[10]`, `[11]` | Medium. In BN2 the direct term was small; it acted through `log_attack_vocab_total`. | `Referer` and `Origin` are scanned without `scheme://authority`; well-formed `Host` and `Accept*` are skipped; scheme and host patterns still fire on parameters, cookies and bodies |
| 4 | Weak minority-class F1 | Mostly the dataset: WAMM labels capture sessions, not requests (section 5). Also `template_marker` matched JSON `[[…]]`. | dataset; `core/features.py` | Not fixable by features alone | Paired template markers; generator v2; evidence breakdown report. `command_injection` is still not generated because its rows have no distinct payload convention. |
| 5 | Models depend on regex vocabulary | Vocabulary also ran over header boilerplate and had no `#` or inline-comment forms | `core/features.py` | Medium | v3 payload surface, `/**/` and `/*!50000…*/` normalisation, `#` and quote-then-`--` comment forms, decimal and hex loopback. Tests cover URL-encoded, double-encoded, HTML-entity and comment-obfuscated payloads. |
| 6 | Confidence of 1.00 | Decision Tree reports raw leaf frequency, so a pure leaf gives 1.0. On m8-v6 held-out data 96% of tree predictions were exactly 1.0. | `core/models/decision_tree.py`, `predict_proba` | Medium | Optional validation-fitted calibration component (section 4) |
| 7 | Logistic Regression underfit (not in the brief) | Two different L2 values gave identical validation scores, so the 100-epoch fit was limited by optimisation | `ML/prism_ml/validation_selection.py` | Medium | `longer` (1,000 epoch) candidate, selected on validation |
| 8 | Probe gate passed false positives (not in the brief) | Normal Set B probes were unchecked and Set A normal probes only failed at 0.90 confidence. m8-v5 passed while LR flagged A3 and BN2. | `ML/prism_ml/manual_probes.py`, `evaluate_probe_gate` | Medium | New rule `normal_probes_not_flagged` |

## 2. Changes

| File | Purpose |
|---|---|
| `core/features.py` | Schema v3: payload surface, new comment, template and URL patterns, scaling policy. v1 and v2 untouched. |
| `core/contracts.py` | Schema 3 supported and the default for new fits; `BundleManifest.calibration` |
| `core/calibration.py` (new) | Temperature and leaf-smoothing maps, `calibration.json` validation |
| `core/bundle_loader.py` | Optional digest-bound `calibration` manifest component applied inside the three handles. Missing, malformed or tampered calibration fails the bundle. |
| `core/models/decision_tree.py` | Optional `smoothing` argument (default 0, unchanged behaviour) |
| `ML/prism_ml/calibration.py` (new) | `fit-calibration` (validation only) and `report-calibration-held-out` (reporting only) |
| `ML/prism_ml/payload_evidence.py` (new) | `report-evidence-breakdown` (reporting only) |
| `ML/prism_ml/augmentation.py` | Generator v2: session header profile on attack and benign rows |
| `ML/prism_ml/validation_selection.py` | `logistic_regression/longer` candidate |
| `ML/prism_ml/manual_probes.py` | Strict normal-probe rule |
| `ML/prism_ml/bundle_export.py`, `parity_fixtures.py`, `offline_installation.py`, `__main__.py` | Carry calibration through export, parity fixtures and install; new CLI commands |
| `ML/retrain_v3.ps1` (new) | The m8-v6 pipeline |
| `core/tests/test_features_v3.py`, `backend/tests/test_calibration_bundle.py`, `ML/tests/test_calibration.py`, `test_payload_evidence.py` (new); other tests updated | Regression and acceptance tests |
| `docs/API.md`, `ML/README.md` | Schema 3, calibration component, retraining notes |

Test fixtures changed in three places because v3 no longer centres binary columns: the pinned zero-variance test now fits schema 2, the b6 fixture keeps its exact logits through explicit weights and bias, and the selection tests count the extra LR candidate.

## 3. Before and after

### Manual probes (LF; CRLF gives identical verdicts in both runs)

`OK` means the expected class. Confidence is the model's own score (calibrated in m8-v6).

| Probe | Expected | m8-v5 LR / DT / ANN | m8-v6 LR / DT / ANN |
|---|---|---|---|
| A1 | normal | OK 0.82 / OK 1.0 / OK 1.0 | OK 0.96 / OK 1.0 / OK 1.0 |
| A2 | normal | OK 0.64 / OK 1.0 / OK 1.0 | OK 0.93 / OK 1.0 / OK 1.0 |
| **A3** | normal | **sql_injection 0.26** / OK / OK | OK 0.93 / OK 0.91 / OK 1.0 |
| A4 | sql_injection | OK 0.93 / OK 0.58 / OK 0.95 | OK 0.74 / **command_injection 0.48** / OK 1.0 |
| A5 | sql_injection | OK / OK / OK | OK / OK / OK |
| A6 | cross_site_scripting | OK 1.0 / OK / OK | OK 0.40 / OK 1.0 / OK 1.0 |
| A7 | path_traversal | OK 0.83 / OK / OK | OK 0.75 / OK / OK |
| **A8** | os or command injection | OK 0.70 / OK / OK | **normal 0.29** / **normal 0.97** / OK 1.0 |
| **BN1** | normal | OK 0.51 / OK / OK | OK 0.98 / OK / OK |
| **BN2** | normal | **sql_injection 0.26** / OK / OK | OK 0.97 / OK / OK |
| BA1, BA2 | sql_injection | OK / OK / OK | OK / OK / OK |
| BA3 | path_traversal | OK 0.89 / OK / OK | OK 0.90 / OK / OK |
| BA4 | cross_site_scripting | OK 1.0 / OK / OK | OK 0.76 / OK / OK |
| **BA5** | os_command_injection | OK 0.43 / OK 1.0 / OK 1.0 | **normal 0.34** / OK 1.0 / OK 1.0 |
| **BA6** | server_side_template_injection | OK 0.19 / OK 1.0 / OK 1.0 | OK 0.39 / OK 1.0 / OK 1.0 |

Fixed: A3, BN1 and BN2 are normal for all three models in both line endings. Regressed: A8 (LR and DT miss it), BA5 (LR misses it) and A4 (the tree names `command_injection`, a class the dataset itself confuses with SQL injection). BN1 and BN2 are no longer near-boundary for LR (0.51 and 0.26 → 0.98 and 0.97).

Gate result for m8-v6: `line_endings_identical`, `set_b_exact_class_by_two_models`, `set_a_no_confident_false_positive`, `normal_probes_not_flagged` and `set_a_key_attacks_detected_by_two_models` pass. `set_b_every_attack_flagged` fails on BA5/Logistic Regression. m8-v5 fails the new `normal_probes_not_flagged` rule on A3 and BN2.

**A8 diagnosis.** `shell_command` fires on A8 and on 0 of 13,852 sampled normal training rows, so this is not an extractor false positive. The tree sends A8 to a leaf holding 73 normal and 1 OS-command training row, and the ANN still gets it right. The training data has few POST-body shell payloads (the dataset has almost none; the generated rows cover them but the tree chose other splits). I did not tune the generator against the probes: that would turn the probes into training signal. This is unresolved.

## 4. Calibration (fitted on validation only)

Parameters: Logistic Regression temperature 0.877, ANN temperature 1.135, Decision Tree leaf pseudo-count 0.173. Predicted classes are unchanged by construction and the fit command refuses to publish otherwise.

| Model | Validation ECE | Held-out ECE (report only) | Held-out NLL | Held-out predictions at exactly 1.0 |
|---|---|---|---|---|
| Logistic Regression | 0.0230 → 0.0149 | 0.0229 → 0.0158 | 0.207 → 0.203 | 0% → 0% |
| Decision Tree | 0.0056 → 0.0032 | 0.0060 → 0.0030 | 3.174 → 0.052 | 96.2% → 0% |
| ANN | 0.0019 → 0.0025 | 0.0017 → 0.0022 | 0.040 → 0.040 | 0.4% → 0.2% |

The ANN was already well calibrated on this data, so calibration slightly worsens its ECE; it is installed for consistency. The tree's raw leaf frequencies were the real problem: held-out negative log-likelihood falls from 3.17 to 0.05. **Calibration does not make a score a guarantee.** Validation and held-out come from the same capture sessions, so these numbers describe familiar traffic. On hand-written probes the calibrated tree still reports 1.00 on most attacks. The dashboard keeps the term "confidence estimate" and the manual-analysis result now says it does not guarantee the verdict is correct (that edit is uncommitted, see section 6).

## 5. Benchmark: m8-v5 against m8-v6 (frozen configuration, held-out scored once)

### Held-out metrics (test split, 105,700 rows)

| Model | Run | Accuracy | Macro precision | Macro recall | Macro F1 | Normal flagged malicious | Malicious classed normal | Mean latency (ms) |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Logistic Regression | m8-v5 | 0.8746 | 0.547 | 0.466 | 0.4546 | 14.91% | 0.69% | 0.83 |
| Logistic Regression | m8-v6 | 0.9467 | 0.460 | 0.443 | 0.4408 | 4.21% | 1.61% | 1.28 |
| Decision Tree | m8-v5 | 0.9839 | 0.780 | 0.743 | 0.7500 | 0.91% | 0.39% | 0.83 |
| Decision Tree | m8-v6 | 0.9860 | 0.798 | 0.766 | 0.7738 | 0.69% | 0.28% | 1.29 |
| ANN | m8-v5 | 0.9860 | 0.775 | 0.733 | 0.7482 | 0.35% | 0.34% | 0.82 |
| ANN | m8-v6 | 0.9860 | 0.786 | 0.728 | 0.7496 | 0.37% | 0.30% | 1.26 |

### Validation macro F1 of the frozen winners

| Model | m8-v5 winner | m8-v5 | m8-v6 winner | m8-v6 |
|---|---|---:|---|---:|
| Logistic Regression | baseline | 0.4545 | longer | 0.4401 |
| Decision Tree | deepest | 0.7725 | deepest | 0.7763 |
| ANN | baseline | 0.7559 | baseline | 0.7492 |

### Per-class precision / recall / F1 (held-out)

**Logistic Regression**

| Class | Support | m8-v5 P / R / F1 | m8-v6 P / R / F1 |
|---|---:|---|---|
| normal | 74027 | 0.997 / 0.851 / 0.918 | 0.993 / 0.958 / 0.975 |
| code_injection | 180 | 0.579 / 0.061 / 0.111 | 0.351 / 0.189 / 0.245 |
| command_injection | 390 | n/a / 0.000 / 0.000 | n/a / 0.000 / 0.000 |
| cross_site_scripting | 434 | 0.676 / 0.115 / 0.197 | 0.010 / 0.002 / 0.004 |
| os_command_injection | 5417 | 0.680 / 0.957 / 0.796 | 0.747 / 0.919 / 0.824 |
| path_traversal | 2658 | 0.965 / 0.904 / 0.933 | 0.995 / 0.902 / 0.946 |
| server_side_request_forgery | 397 | 0.347 / 0.315 / 0.330 | 0.169 / 0.025 / 0.044 |
| server_side_template_injection | 284 | 0.000 / 0.000 / 0.000 | 0.000 / 0.000 / 0.000 |
| sql_injection | 21913 | 0.681 / 0.989 / 0.807 | 0.874 / 0.992 / 0.929 |

**Decision Tree**

| Class | Support | m8-v5 P / R / F1 | m8-v6 P / R / F1 |
|---|---:|---|---|
| normal | 74027 | 0.998 / 0.991 / 0.995 | 0.999 / 0.993 / 0.996 |
| code_injection | 180 | 0.655 / 0.739 / 0.695 | 0.685 / 0.761 / 0.721 |
| command_injection | 390 | 0.540 / 0.710 / 0.614 | 0.622 / 0.687 / 0.653 |
| cross_site_scripting | 434 | 0.590 / 0.341 / 0.432 | 0.511 / 0.470 / 0.490 |
| os_command_injection | 5417 | 0.932 / 0.983 / 0.957 | 0.962 / 0.979 / 0.971 |
| path_traversal | 2658 | 0.938 / 0.962 / 0.950 | 0.912 / 0.966 / 0.938 |
| server_side_request_forgery | 397 | 0.736 / 0.625 / 0.676 | 0.757 / 0.668 / 0.710 |
| server_side_template_injection | 284 | 0.649 / 0.338 / 0.444 | 0.755 / 0.370 / 0.496 |
| sql_injection | 21913 | 0.979 / 0.998 / 0.988 | 0.982 / 0.997 / 0.990 |

**ANN**

| Class | Support | m8-v5 P / R / F1 | m8-v6 P / R / F1 |
|---|---:|---|---|
| normal | 74027 | 0.999 / 0.997 / 0.998 | 0.999 / 0.996 / 0.998 |
| code_injection | 180 | 0.601 / 0.678 / 0.637 | 0.669 / 0.672 / 0.670 |
| command_injection | 390 | 0.439 / 0.500 / 0.468 | 0.558 / 0.421 / 0.480 |
| cross_site_scripting | 434 | 0.610 / 0.382 / 0.470 | 0.662 / 0.353 / 0.460 |
| os_command_injection | 5417 | 0.953 / 0.986 / 0.969 | 0.963 / 0.983 / 0.973 |
| path_traversal | 2658 | 0.959 / 0.947 / 0.953 | 0.950 / 0.955 / 0.953 |
| server_side_request_forgery | 397 | 0.826 / 0.584 / 0.684 | 0.742 / 0.579 / 0.651 |
| server_side_template_injection | 284 | 0.611 / 0.532 / 0.569 | 0.557 / 0.602 / 0.579 |
| sql_injection | 21913 | 0.981 / 0.992 / 0.986 | 0.975 / 0.993 / 0.984 |

### Confusion matrices, m8-v6 held-out (rows actual, columns predicted)

**Logistic Regression**

| actual \ predicted | normal | code | cmd | xss | os_cmd | path | ssrf | ssti | sqli |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| normal | 70911 | 24 | 0 | 23 | 609 | 11 | 49 | 84 | 2316 |
| code | 17 | 34 | 0 | 0 | 48 | 0 | 0 | 1 | 80 |
| cmd | 4 | 8 | 0 | 0 | 154 | 0 | 0 | 0 | 224 |
| xss | 54 | 4 | 0 | 1 | 326 | 0 | 0 | 0 | 49 |
| os_cmd | 123 | 12 | 0 | 7 | 4976 | 0 | 0 | 0 | 299 |
| path | 198 | 1 | 0 | 0 | 44 | 2397 | 0 | 2 | 16 |
| ssrf | 35 | 1 | 0 | 64 | 237 | 0 | 10 | 0 | 50 |
| ssti | 9 | 0 | 0 | 0 | 173 | 0 | 0 | 0 | 102 |
| sqli | 70 | 13 | 0 | 1 | 95 | 0 | 0 | 0 | 21734 |

**Decision Tree**

| actual \ predicted | normal | code | cmd | xss | os_cmd | path | ssrf | ssti | sqli |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| normal | 73515 | 11 | 19 | 4 | 86 | 227 | 35 | 15 | 115 |
| code | 4 | 137 | 10 | 2 | 17 | 4 | 3 | 1 | 2 |
| cmd | 0 | 6 | 268 | 26 | 7 | 2 | 6 | 0 | 75 |
| xss | 8 | 25 | 67 | 204 | 20 | 12 | 6 | 17 | 75 |
| os_cmd | 5 | 3 | 22 | 16 | 5303 | 0 | 24 | 1 | 43 |
| path | 58 | 11 | 6 | 5 | 2 | 2568 | 6 | 0 | 2 |
| ssrf | 5 | 5 | 5 | 5 | 58 | 2 | 265 | 0 | 52 |
| ssti | 1 | 2 | 23 | 109 | 6 | 0 | 3 | 105 | 35 |
| sqli | 7 | 0 | 11 | 28 | 11 | 0 | 2 | 0 | 21854 |

**ANN**

| actual \ predicted | normal | code | cmd | xss | os_cmd | path | ssrf | ssti | sqli |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| normal | 73755 | 17 | 4 | 1 | 44 | 73 | 15 | 6 | 112 |
| code | 0 | 121 | 5 | 1 | 2 | 28 | 20 | 1 | 2 |
| cmd | 0 | 6 | 164 | 9 | 7 | 10 | 7 | 13 | 174 |
| xss | 1 | 17 | 1 | 153 | 37 | 17 | 10 | 96 | 102 |
| os_cmd | 1 | 0 | 0 | 3 | 5325 | 0 | 22 | 8 | 58 |
| path | 84 | 16 | 3 | 0 | 9 | 2538 | 6 | 0 | 2 |
| ssrf | 3 | 4 | 0 | 4 | 77 | 5 | 230 | 6 | 68 |
| ssti | 0 | 0 | 0 | 60 | 10 | 0 | 0 | 171 | 43 |
| sqli | 5 | 0 | 117 | 0 | 20 | 0 | 0 | 6 | 21765 |


Latency is feature extraction plus prediction on 256 test rows. It rose from about 0.83 ms to about 1.27 ms mean for all three models, because v3 parses the request into a payload surface before matching.

### What changed and what did not
- Logistic Regression: normal requests flagged malicious fall from 14.9% to 4.2%, and SQL-injection F1 rises from 0.807 to 0.929. Its macro F1 is slightly lower (0.455 → 0.441): XSS and SSRF collapse (recall 0.115 → 0.002 and 0.315 → 0.025) because their earlier recall came from the `Accept`-header session fingerprint.
- Decision Tree: macro F1 0.750 → 0.774 and fewer false alarms (0.91% → 0.69%).
- ANN: essentially unchanged (macro F1 0.748 → 0.750). Normal flagged malicious rose from 0.35% to 0.37%, 13 more requests (259 → 272 of 74,027), which fails the "no worse" rule I set before the run.
- Minority classes remain weak: ANN F1 for XSS is 0.46, SSTI 0.58 and command injection 0.48. The improvement the brief asked for did not materialise, for the reason below.

### Why minority-class F1 is capped (`reports/evidence/evidence_breakdown.json`)
WAMM labels capture sessions. Share of held-out rows with no payload evidence (any v3 vocabulary group except `url_scheme`) and ANN recall on them, m8-v6:

| Class | Rows with no payload evidence | Recall without | Recall with |
|---|---:|---:|---:|
| cross_site_scripting | 74.7% | 0.37 | 0.30 |
| server_side_request_forgery | 94.5% | 0.59 | 0.36 |
| server_side_template_injection | 44.0% | 0.14 | 0.97 |
| command_injection | 33.1% | 0.10 | 0.58 |
| code_injection | 47.8% | 0.49 | 0.84 |
| os_command_injection | 56.8% | 0.98 | 0.99 |

OS-command rows with no payload are still recalled at 98%: the models recognise the capture session, not the attack. The percentages are a regex estimate, supported by hand inspection of sample rows (sign-in and ad-auction requests). Held-out rows share capture sessions with training, so held-out scores overstate how the models treat hand-written requests.

## 6. Remaining limitations and decision

1. **Not installed.** The gate fails on BA5/LR, the ANN normal-flagged rate is 0.02 percentage points above m8-v5's, and A8 regressed for two models. m8-v5 stays installed. It has two known false positives (A3 and BN2 for Logistic Regression).
2. **A8 and BA5 are open.** A Logistic Regression over these 54 features cannot be forced to flag them without hurting normal traffic. I have not iterated against the probes, to avoid training on the evaluation set. A principled next step is a larger, independently written pool of probes.
3. **Minority classes are limited by session labelling** (section 5) and `command_injection` has no distinct payload convention in WAMM. Feature work cannot lift that ceiling.
4. **Calibration** reflects validation data from familiar sessions only (section 4).
5. **Uncommitted web change.** `web/components/prism/manual-analysis.tsx` carries a one-line caveat under the score. It is not committed because neighbouring web files contain your earlier uncommitted work.
6. Compatibility: with the new code, the installed m8-v5 (schema 2, no calibration) produces identical probe verdicts, class and confidence, for all 32 probe rows and three models. Only the gate gains a rule.

## 7. Tests run

Run on the final committed code (the uncommitted `manual-analysis.tsx` caveat does not affect them):

| Suite | Command | Result |
|---|---|---|
| Core | `unittest discover -s core/tests -t .` | 56 tests, OK |
| Backend | `unittest discover -s backend/tests -t .` | 294 tests, OK (1 skipped) |
| ML | `unittest discover -s tests` from `ML/` | 169 tests, OK |

Also run on real artifacts: `fit-calibration`, `install-offline` (which runs parity fixtures, sample-pack and benchmark-identity checks) and `score-manual-probes` on m8-v6; the m8-v5 compatibility check in section 6; and a smoke install of m8-v5 with a calibration component. The web test suite (`web/tests`) and the in-browser dashboard flow were **not** run, so manual, simulation and bulk parity through the dashboard origin is covered only by the backend tests and the parity fixtures, not by `verify-served-installation`.

## 8. Reproduce

Run from the repository root in PowerShell. Each stage skips when its output exists.

```powershell
# Retrain, fit calibration (validation only), score held-out once, install and score probes (about 3.5 hours)
pwsh ML/retrain_v3.ps1 -Run runs/m8-v6 -BundleId prism-wamm-v3 -SyntheticRowsPerClass 3000
```

```powershell
# Validation selection and calibration only, from an existing inputs directory
cd ML; $env:PYTHONPATH='..'
..\.venv\Scripts\python.exe -m prism_ml select-validation-winners --inputs-dir runs/m8-v6/inputs --inputs-id <inputs-id> --split-dir runs/m2-115-split-a --selected-dir runs/m8-v6/budget/selected --output-dir runs/m8-v6/selection --synthetic-rows-per-class 3000
..\.venv\Scripts\python.exe -m prism_ml fit-calibration --inputs-dir runs/m8-v6/inputs --inputs-id <inputs-id> --freeze-dir runs/m8-v6/selection --freeze-id <freeze-id> --output-dir runs/m8-v6/calibration
```

```powershell
# Held-out evaluation and reporting-only analyses (after the freeze)
..\.venv\Scripts\python.exe -m prism_ml score-held-out --freeze-dir runs/m8-v6/selection --freeze-id <freeze-id> --handoff-dir data/processed/m1-88-a --split-dir runs/m2-115-split-a --selected-dir runs/m8-v6/budget/selected --output-dir runs/m8-v6/held-out
..\.venv\Scripts\python.exe -m prism_ml report-calibration-held-out --freeze-dir runs/m8-v6/selection --freeze-id <freeze-id> --handoff-dir data/processed/m1-88-a --split-dir runs/m2-115-split-a --selected-dir runs/m8-v6/budget/selected --calibration-dir runs/m8-v6/calibration --calibration-id <calibration-id> --output-dir runs/m8-v6/reports/calibration
..\.venv\Scripts\python.exe -m prism_ml report-evidence-breakdown --freeze-dir runs/m8-v6/selection --freeze-id <freeze-id> --handoff-dir data/processed/m1-88-a --split-dir runs/m2-115-split-a --held-out-dir runs/m8-v6/held-out --output-dir runs/m8-v6/reports/evidence
```

```powershell
# Manual probes on an installed bundle
..\.venv\Scripts\python.exe -m prism_ml score-manual-probes --bundle-dir runs/m8-v6/install/generations/<generation>/bundle_v1 --output runs/m8-v6/manual_probes.json
```

```powershell
# Full test suite (from the repository root)
.\.venv\Scripts\python.exe -m unittest discover -s core/tests -t .
.\.venv\Scripts\python.exe -m unittest discover -s backend/tests -t .
cd ML; $env:PYTHONPATH='..'; ..\.venv\Scripts\python.exe -m unittest discover -s tests
```

To install the new bundle only after a passing gate, point `install_dir` in `release/demo-config.json` at `ML/runs/m8-v6/install` (the same pointer `PRISM_INSTALL_DIR` uses; `backend/tests/test_release_config.py` asserts the path and needs the matching edit).
