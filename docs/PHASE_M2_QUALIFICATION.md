# M2.5 training budget verification

The offline M2 CLI verified the pinned WAMM split and 25,000-row pilot. The training budget is **unqualified**. The three from-scratch trainer adapters are pending, so the run could not measure any model fit or select a training subset. [Prism #118](https://github.com/alisameh05/Prism/issues/118)

## Verified inputs

The local archive SHA-256, pinned revision, Git blob, and all six M1 handoff digests matched the verified artifacts. The split verifier replayed the allocation at seed `114`. A fresh split publication reproduced the same split IDs and byte-identical manifest and group membership. [M1 pinned archive and handoff](../ML/README.md#pinned-archive-qualification)

| Partition | Rows | Groups | Classes | Split ID |
| --- | ---: | ---: | ---: | --- |
| Train | 493,265 | 143,034 | 9 | `b5c963e646054ac8f759e4f59cb85a57706810c2cb87707482e17fb88332b8e2` |
| Validation | 105,700 | 84,598 | 9 | `eb895178840cb2ee57f8b28860c2f9950cbd5b291fc725bc2dfab483361627ea` |
| Test | 105,700 | 84,597 | 9 | `4aaaae1aa97d20fb3d38e2fff00326725b8a3fd790bd29887d421c6dffb00e99` |

Train/validation, train/test, and validation/test each shared zero groups. All 6,568 pilot groups belonged to train, and the pilot as a whole covered all nine classes. The B2 shared artifact reader loaded the digest-checked pilot preprocessor and label map. The verifier reproduced the fitted scaling statistics from the pilot rows and confirmed 36 features and the published order of all nine labels. [Pilot class order and counts](../ML/README.md#pinned-wamm-pilot-evidence)

| Input or export | Verified ID or SHA-256 |
| --- | --- |
| Pinned WAMM revision | `2783eab560c4355f5976a57fc2e97a2e6c5c79a1` |
| Pinned WAMM archive Git blob | `c139f63166eaa8337301285f9adf3cbb398660e7` |
| Pinned WAMM archive SHA-256 | `2631c31b8f4bdc389365274e6f22d9753534ef1e2eab52f3d1fd20c4f6bc65c9` |
| Frozen split run ID | `c61072987468b2e37dacfb799bb03c4374e97d892b8d0f761c2d55b72cdd8e0d` |
| Frozen split manifest SHA-256 | `a5c07c309fa2a87ec6ac89e395d1ab2faf9f6b8416ac6131b125fece853e6030` |
| Frozen group membership SHA-256 | `3c9c150afbc8d5bac5c33864e7318ca34ee532ee144636683be7cff9382c7fa7` |
| Pilot candidate and fitted subset ID | `c4639a2192b013ba1ee6cb117ff8995cb710fb1a89cd869c25f4586d85f9462c` |
| Pilot artifact ID | `9dba6353fa4bb4992cd63a7057cf110165a63b733a32333bce8927154ab84101` |

## Budget attempt

The available Windows 11 host (build `26300`) had an Intel Core i7-13620H, 16 logical processors, 13,941,923,840 bytes of OS-visible RAM, Python 3.13.7, and NumPy 2.4.4. The run used Prism revision `7fdf1d6` and the production CLI with sequential worker processes. Each worker prepared the same representation and label order. The CLI measures preprocessing and fit separately using `perf_counter` and records each worker's peak working set in bytes, including preprocessing and native allocations. [Measurement procedure](../ML/README.md#measure-the-three-baseline-fits)

The pilot was the only candidate entered. The configured baselines all used seed `116` and unweighted classes.

| Model | Configured baseline | Preprocessing (s) | Worker peak (bytes) | Fit time |
| --- | --- | ---: | ---: | --- |
| Logistic Regression | Gradient descent, 100 epochs, learning rate 0.1, L2 0.01 | 37.73 | 98,914,304 | Unavailable |
| Decision Tree | Entropy, maximum depth 8, minimum split 10 samples, minimum leaf 5 samples | 46.50 | 99,680,256 | Unavailable |
| ANN | 32 ReLU units, Adam, 30 epochs, batch size 256, learning rate 0.001, L2 0 | 50.52 | 99,344,384 | Unavailable |

Each worker stopped at trainer loading with `trainer_unavailable`. The recorded peaks cover preprocessing and trainer lookup. The log retained the frozen validation and test IDs and stopped with `one_or_more_fits_ineligible`. The budget command and reuse verifier both exited with status `1`. The reuse verifier reported `unqualified_budget`. Test evaluation remains reserved for M6.

| Local report under `ML/runs/m2-118-budget-a/` | SHA-256 |
| --- | --- |
| `training_budget_log.json` | `d224ba50372b040498ac279b7ca5976642b96160497737c85a84005ac59d2ce5` |
| `attempts/1/measurement/measurement.json` | `6e5badd3eeb151363ea44cf8b73e0d9a8bf27cd4675def86697dc2d22ab0334b` |

## Reproduce and resume

From `ML/`, use a fresh output path for each run. The input paths below are the local directories used for this verification. In a fresh workspace, prepare the M1 handoff, freeze the split at seed `114`, and publish the pilot with target `25000`. Check the resulting IDs against the tables above. [Prepare M1](../ML/README.md#set-up-and-run-m1) · [Freeze the split](../ML/README.md#freeze-and-verify-the-m2-split) · [Publish the pilot](../ML/README.md#publish-and-verify-the-m2-training-pilot)

```powershell
$prismPython = '../.venv/Scripts/python.exe'
$prismHandoff = 'data/processed/m1-88-a'
$prismSplit = 'runs/m2-115-split-a'
$prismPilot = 'runs/m2-115-pilot-final'
$prismReplay = 'runs/m2-118-split-replay'
$prismBudget = 'runs/m2-118-budget-a'

& $prismPython -m prism_ml split --handoff-dir $prismHandoff --output-dir $prismReplay --seed 114
Get-FileHash -LiteralPath "$prismSplit/split_manifest.json", "$prismReplay/split_manifest.json", "$prismSplit/group_membership.csv", "$prismReplay/group_membership.csv"
& $prismPython -m prism_ml training-budget --handoff-dir $prismHandoff --split-dir $prismSplit --pilot-dir $prismPilot --output-dir $prismBudget
& $prismPython -m prism_ml verify-selected-subset --handoff-dir $prismHandoff --split-dir $prismSplit --pilot-dir $prismPilot --budget-dir $prismBudget
```

On the demo laptop, rerun `training-budget` in a fresh directory once `prism_ml.baseline_trainers` provides all three adapters. Retain `training_budget_log.json` and each `attempts/*/measurement/measurement.json`. The CLI starts with the pilot, doubles after a pass, and halves the target after a pilot resource overage. It selects the largest actual row count measured with all three fits at or below 1,800 fit seconds and 4,294,967,296 peak bytes per job.

After a qualified run, replay `verify-selected-subset` against the new budget directory before comparative training. Reuse its verified training membership, fitted preprocessor and label map, along with the unchanged validation and test IDs. Keep the archive, WAMM row text, membership files, and generated logs under the Git-ignored `ML/Dataset/`, `ML/data/` and `ML/runs/` directories.
