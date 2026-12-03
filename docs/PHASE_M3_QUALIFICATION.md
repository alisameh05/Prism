# M3.5 WAMM three-model qualification

The offline milestone command verified the 25,000-row WAMM pilot, fitted all three binary classifiers and evaluated them against the same 105,700 frozen validation rows. The held-out test cohort is reserved for M6. [Prism #162](https://github.com/alisameh05/Prism/issues/162)

## Verified inputs

| Cohort | Rows | Groups | Normal | Malicious |
| --- | ---: | ---: | ---: | ---: |
| Training pilot | 25,000 | 6,568 | 18,451 | 6,549 |
| Frozen validation | 105,700 | 84,598 | 74,027 | 31,673 |

The pilot-fitted preprocessor produced 36 features for both cohorts. The binary map assigns 0 to `normal` and 1 to each of the eight other verified WAMM classes. [M2 input qualification](PHASE_M2_QUALIFICATION.md#verified-inputs)

| Input | Verified ID or SHA-256 |
| --- | --- |
| Pilot candidate | `c4639a2192b013ba1ee6cb117ff8995cb710fb1a89cd869c25f4586d85f9462c` |
| Pilot artifact | `9dba6353fa4bb4992cd63a7057cf110165a63b733a32333bce8927154ab84101` |
| Pilot preprocessor SHA-256 | `d429b9b0d524904399236da782a5a6b9b93c00305af9ad2b44bbf685b9be55f7` |
| Ordered label map SHA-256 | `df7a4a0eba01103cdf84b8393509556375ca8737d2e344d8295f9ad937c9ab70` |
| Frozen validation split | `eb895178840cb2ee57f8b28860c2f9950cbd5b291fc725bc2dfab483361627ea` |

## Measured validation results

| Model | TN | FP | FN | TP | Accuracy | Malicious precision | Malicious recall | Malicious F1 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Logistic Regression | 41,144 | 32,883 | 825 | 30,848 | 68.11% | 48.40% | 97.40% | 64.67% |
| Decision Tree | 68,860 | 5,167 | 688 | 30,985 | 94.46% | 85.71% | 97.83% | 91.37% |
| ANN | 66,596 | 7,431 | 1,110 | 30,563 | 91.92% | 80.44% | 96.50% | 87.74% |

The Decision Tree raised the fewest false alarms (5,167) and missed the fewest malicious requests (688). Logistic Regression caught 97.40% of malicious requests and raised 32,883 false alarms, so fewer than half of its malicious predictions were correct. Each model's TN plus FP matches the normal support, and FN plus TP matches the malicious support.

The Logistic Regression gradient check perturbed three weights and the bias by `1e-6` on a fixed float64 example. Its maximum absolute error was `1.2374845592688644e-10`, below the strict `1e-5` threshold. Each trainer recorded seed `116`. The split used seed `114`. The report records model settings, decision rules, loss histories for Logistic Regression and ANN, and fitted tree size. [Aggregate evidence](../ML/evidence/m3/binary_milestone_evidence.json)

| Model | Trainer source revision |
| --- | --- |
| Logistic Regression | [`a34e2d8`](https://github.com/alisameh05/Prism/blob/a34e2d82efa8a9c4aafb8732df4c1974edff4746/ML/prism_ml/trainers/train_binary_lr.py) |
| Decision Tree | [`df4ca23`](https://github.com/alisameh05/Prism/blob/df4ca23a372313a3db3384b3aa8a14e67862664a/ML/prism_ml/trainers/train_tree.py) |
| ANN | [`39c9bbc`](https://github.com/alisameh05/Prism/blob/39c9bbcdf622906a7cbb00d155d6282b505c2e6f/ML/prism_ml/trainers/train_ann.py) |

## Replay

Run from `ML/` using a fresh output directory. To recreate the inputs, follow the linked M1, split and pilot commands and check the IDs above. [Prepare M1](../ML/README.md#set-up-and-run-m1) · [Freeze the split](../ML/README.md#freeze-and-verify-the-m2-split) · [Publish the pilot](../ML/README.md#publish-and-verify-the-m2-training-pilot)

```powershell
$prismPython = '../.venv/Scripts/python.exe'
$env:OPENBLAS_NUM_THREADS = '1'
& $prismPython -m prism_ml binary-milestone --all-models --handoff-dir data/processed/m1-88-a --split-dir runs/m2-115-split-a --pilot-dir runs/m2-115-pilot-final --output-dir runs/m3-milestone-replay
Get-FileHash -LiteralPath 'runs/m3-milestone-replay/binary_milestone_evidence.json' -Algorithm SHA256
```

Two offline runs with Windows, Python 3.13.7, NumPy 2.4.4 and one OpenBLAS thread produced the same report SHA-256. Compare counts and input IDs exactly. Different NumPy or BLAS builds can change the last digits of diagnostic floats. For those fields use `rtol=1e-8` and `atol=1e-10` and independently require the gradient error to be below `1e-5`.

```text
7313ad84da6da96c115b5311bf9e0ddf5da84f32451288adedfa688096fba5ae
```

Run the inert fixture, deterministic replay, and failure tests with `& $prismPython -m unittest tests.test_binary_milestone` from `ML/`. The cases exercise aggregate-only output, crossed membership, a failing gradient check, a failing fit and preservation of a successful destination.

Open the companion notebook in the project kernel and choose **Restart Kernel and Run All Cells**. It computes fixture examples first and reads the published report for the measured comparison. Set `PRISM_M3_MILESTONE_REPORT` to an absolute path to inspect a fresh WAMM replay. [Three-model teaching notebook](../ML/notebooks/m3/05_three_model_milestone.ipynb)
