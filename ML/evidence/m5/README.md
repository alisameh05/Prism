# Controlled studies

Each downloadable M5 measurement report contains the full original study results, including variant settings, model revisions, the dataset and split identities, measurement conditions, and the recorded CLI command. Open the associated figure alongside its report. The qualification JSON identifies the measured source revision and the digests of the original and replay evidence.

Run the downloaded `01_controlled_studies.ipynb` from a local Prism checkout. Place it in `ML/notebooks/m5/`, install the project with its `notebooks` extra, and use that environment as the kernel. Run all cells to reproduce the four study workflows on the notebook's inert fixture. The notebook writes fresh reports and figures under `ML/runs/`.

The indexed `experiments.py` contains the study implementations used by the notebook and CLI. To replay a WAMM study, use the matching verified M5 input snapshot and the arguments in the original report. From `ML/`, use the project's Python interpreter and replace the recorded input and output paths with the local snapshot and a fresh output directory. Match the recorded software and resource conditions when comparing timing and memory. Raw WAMM data and fitted input arrays are kept in the local training workspace.

The benchmark retains M5 model revisions separately from the installed M6 winners. The reader marks a study historical when its revision differs from the installed winner. The indexed M6 freeze and selection reports contain the validation candidate results and family-level ties.
