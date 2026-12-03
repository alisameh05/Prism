# M2.5 training budget verification

The demo laptop qualified **493,265 training rows across 143,034 groups**, the whole frozen training partition. All three from-scratch baselines completed within 30 minutes per fit and 4 GiB peak working set per worker. [Prism #118](https://github.com/alisameh05/Prism/issues/118)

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

## Measurement configuration

The qualification used the Lenovo LOQ 15IRH8 with an Intel Core i7-13620H, 16 logical processors, 13,941,923,840 bytes of OS-visible RAM, Windows 11 build `26300.10075`, Python 3.13.7, and NumPy 2.4.4. The measured Prism revision was `dd8279f2fc42412d336bc9be72902af6505f78c6`, which includes the real trainer integration through master revision `85a4779ab22d2cdffff2125751e9557a620e9397`. [M4 trainer integration](https://github.com/alisameh05/Prism/pull/156)

Each baseline fit ran sequentially in its own process on the same candidate, feature representation, and class order. The CLI measured preprocessing and fit durations separately with `perf_counter`. The Windows `PeakWorkingSetSize` counter includes the worker's preprocessing allocations, NumPy arrays, and native threads. The run recorded no explicit BLAS thread-count overrides. [Measurement procedure](../ML/README.md#measure-the-three-baseline-fits)

| Model | Configuration |
| --- | --- |
| Logistic Regression | Gradient descent, 100 epochs, learning rate 0.1, L2 0.01 |
| Decision Tree | Entropy, maximum depth 8, minimum split 10 samples, minimum leaf 5 samples |
| ANN | 32 ReLU units, Adam, 30 epochs, batch size 256, learning rate 0.001, L2 0 |

All baselines used seed `116` and unweighted classes. The held-out test cohort is reserved for M6.

## Candidate results

The CLI measured the pilot, doubled the target after each pass, and capped the last target at the frozen training partition size. Each of the six candidates contained all nine classes and retained the frozen validation and test IDs. All 18 fits passed. The run reached `training_capacity_reached` after candidate 6, the largest measured candidate and the full training partition.

| Attempt | Target rows | Actual rows | Training groups | Classes | Candidate ID |
| ---: | ---: | ---: | ---: | ---: | --- |
| 1 | 25,000 | 25,000 | 6,568 | 9 | `c4639a2192b013ba1ee6cb117ff8995cb710fb1a89cd869c25f4586d85f9462c` |
| 2 | 50,000 | 50,000 | 13,196 | 9 | `0d9ec59b1e553120c182b62586ee44212bd87f751534382a8c481f6379f59932` |
| 3 | 100,000 | 100,000 | 26,266 | 9 | `77eef6883ab0c592418508eafb15f4547f253e1ef140c482e8c2eb46fd04b91f` |
| 4 | 200,000 | 200,000 | 55,569 | 9 | `6aae467800c530ceacb412a42c2bfe627afb7284dc601653c0dbca908820b34c` |
| 5 | 400,000 | 400,000 | 116,451 | 9 | `8eafe6c8791440e6735dd95cb93cc35d93e52bcc7c99bfd6db4ce854086b0c20` |
| 6 | 493,265 | 493,265 | 143,034 | 9 | `bb50db95474f09813a7e1274784ef8bd8692b454ccb79fd3ccf0505a98bc13cd` |

| Attempt | Actual rows | Model | Preprocessing (s) | Fit (s) | Worker peak (bytes) | Outcome |
| ---: | ---: | --- | ---: | ---: | ---: | --- |
| 1 | 25,000 | Logistic Regression | 46.24 | 2.24 | 99,217,408 | passed |
| 1 | 25,000 | Decision Tree | 35.74 | 1.92 | 98,951,168 | passed |
| 1 | 25,000 | ANN | 47.87 | 5.68 | 98,877,440 | passed |
| 2 | 50,000 | Logistic Regression | 70.00 | 4.52 | 156,524,544 | passed |
| 2 | 50,000 | Decision Tree | 68.99 | 6.33 | 156,712,960 | passed |
| 2 | 50,000 | ANN | 80.51 | 7.53 | 156,790,784 | passed |
| 3 | 100,000 | Logistic Regression | 143.35 | 7.94 | 269,275,136 | passed |
| 3 | 100,000 | Decision Tree | 82.16 | 5.21 | 269,070,336 | passed |
| 3 | 100,000 | ANN | 76.99 | 4.64 | 268,759,040 | passed |
| 4 | 200,000 | Logistic Regression | 109.07 | 8.37 | 507,822,080 | passed |
| 4 | 200,000 | Decision Tree | 134.05 | 4.44 | 507,113,472 | passed |
| 4 | 200,000 | ANN | 149.23 | 11.46 | 507,920,384 | passed |
| 5 | 400,000 | Logistic Regression | 301.33 | 13.94 | 934,834,176 | passed |
| 5 | 400,000 | Decision Tree | 342.74 | 8.69 | 985,956,352 | passed |
| 5 | 400,000 | ANN | 257.43 | 21.13 | 987,209,728 | passed |
| 6 | 493,265 | Logistic Regression | 284.73 | 21.04 | 1,229,844,480 | passed |
| 6 | 493,265 | Decision Tree | 335.64 | 11.29 | 1,147,985,920 | passed |
| 6 | 493,265 | ANN | 554.68 | 74.07 | 1,161,871,360 | passed |

Candidate 6 met the limits of 1,800 fit seconds and 4,294,967,296 peak bytes per job. Its longest fit was the ANN at 74.07 seconds, and its highest worker peak was Logistic Regression at 1,229,844,480 bytes.

## Selected subset handoff

Use candidate `bb50db95474f09813a7e1274784ef8bd8692b454ccb79fd3ccf0505a98bc13cd` and artifact `64e7da47b30e2251acf112e2f58d01d5bfec262a19bf43a046703a6b2d92afb2` for subsequent comparative training. The selected export contains whole training groups, a training-fitted 36-feature preprocessor, and the existing ordered label map. The handoff binds the candidate to the frozen split IDs above and the canonical budget-log SHA-256 `52624f0d1f3f46bb4322d6f061cf960cc6729af72b7556ab9a42f6243932fbd0`.

The `training-budget` command exited successfully, and `verify-selected-subset` independently reloaded the handoff and confirmed the same candidate ID and 493,265 rows. Use the verified export for the shared training representation and apply its fitted preprocessor to the frozen validation cohort.

| Local file under `ML/runs/m2-118-qualified-01/` | File SHA-256 |
| --- | --- |
| `training_budget_log.json` | `4f56955d1ee9a6820fb3ddf93df2e9f085d7c2bafd7352929181c80bbfb5f6a5` |
| `selected/selected_subset.json` | `c6b7e4245924cdf29edf9aabfde997f5b85643aee7b86631023334b390a53b1e` |
| `selected/pilot_manifest.json` | `56ebef2d909d12b695c178e6e7d449411ec87a28060b62f3ffacc12512ff2d96` |
| `selected/candidate_groups.csv` | `0b405aa8650f211c57b7196c56efaaa92ab1cc4d9ef470c239770cbb8e59df6c` |
| `selected/preprocessor.json` | `4d58d3c950f9863d512f954114f94eb53ee9f80dc6808fc202a78ec71634e9ad` |
| `selected/labels.json` | `df7a4a0eba01103cdf84b8393509556375ca8737d2e344d8295f9ad937c9ab70` |
| `attempts/1/measurement/measurement.json` | `a577dc2334d8bb717dba7703007c6909a916cefe4f1b530ddf4c5f9372f88acd` |
| `attempts/2/measurement/measurement.json` | `df8ccc677fe9f8f2142b060708b06637173bafe014ab291881e8f63edbfb7953` |
| `attempts/3/measurement/measurement.json` | `cf72c333b7da7c7c81b80517d38e9638509f3d0c36c09fc2f4c24c141478849c` |
| `attempts/4/measurement/measurement.json` | `3d0bb6a86eb63f01975070fa700a3fcb2b587e1ed47929644b3af03828da9bbf` |
| `attempts/5/measurement/measurement.json` | `ff30b93f5914b8f8f9b70ed63c114c9574ddc972e79fadfb962f11d2228417fb` |
| `attempts/6/measurement/measurement.json` | `3bdedf940645705b689786e43818b3ebe0b38a84ea235043197c8d05f41ff2a6` |

## Earlier unqualified attempt

Before the M4 adapters landed, Prism revision `7fdf1d6` verified the inputs and attempted the pilot on the same Windows host. Each of the three workers stopped at trainer loading with `trainer_unavailable`. The budget command and reuse verifier both exited with status `1`. The reuse verifier reported `unqualified_budget`.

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
$prismBudget = 'runs/m2-118-qualified-01'

& $prismPython -m prism_ml split --handoff-dir $prismHandoff --output-dir $prismReplay --seed 114
Get-FileHash -LiteralPath "$prismSplit/split_manifest.json", "$prismReplay/split_manifest.json", "$prismSplit/group_membership.csv", "$prismReplay/group_membership.csv"
& $prismPython -m prism_ml training-budget --handoff-dir $prismHandoff --split-dir $prismSplit --pilot-dir $prismPilot --output-dir $prismBudget
& $prismPython -m prism_ml verify-selected-subset --handoff-dir $prismHandoff --split-dir $prismSplit --pilot-dir $prismPilot --budget-dir $prismBudget
```

Retain `training_budget_log.json` and each `attempts/*/measurement/measurement.json`. The CLI starts with the pilot, doubles after a pass, and halves the target after a pilot resource overage. It selects the largest actual row count measured with all three fits at or below 1,800 fit seconds and 4,294,967,296 peak bytes per job.

After a qualified run, replay `verify-selected-subset` against the new budget directory before comparative training. Reuse its verified training membership, fitted preprocessor and label map, along with the unchanged validation and test IDs. Keep the archive, WAMM row text, membership files, and generated logs under the Git-ignored `ML/Dataset/`, `ML/data/` and `ML/runs/` directories.
