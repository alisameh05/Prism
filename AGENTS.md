# Prism agent guide

<!-- bmad:context -->
<!-- Verified 2026-11-27 against 23bbd0b39728ceb70bfdbaac43b5ee67134e185d. Managed by bmad-project-context. Keep separately maintained sections outside these markers. -->

## Project scope

Prism is a local academic demonstration that classifies HTTP request text with Logistic Regression, Decision Tree, and a small Artificial Neural Network. Its agreed architecture uses a Next.js dashboard, a FastAPI backend with SQLite, and shared Python/NumPy inference with offline training. Keep work within the local detection and benchmarking scope described in the [PRD](docs/PRD.md#non-goals).

## Where to work

| Task | Read |
| --- | --- |
| Product scope, acceptance and model-training decisions | [PRD](docs/PRD.md) and the [course requirements](Prism_Project_Requirements.pdf). |
| Technical requirements and integration gates | [TRD](docs/TRD.md), including its document status and [open implementation contracts](docs/TRD.md#open-implementation-contracts). |
| Component ownership, persistence and recovery | [Architecture](docs/ARCHITECTURE.md#invariants--rules). |
| HTTP interfaces and training artifact handoff | [API contracts](docs/API.md) and the [decision register](docs/API.md#decision-register). Resolve affected open wire decisions before independent frontend and backend integration. |
| UI, content and interaction work | Apply the tokens and visual principles in [DESIGN.md](docs/DESIGN.md) to Prism's own screens, content and interaction patterns. Use [EXPERIENCE.md](docs/EXPERIENCE.md) for navigation, page behavior and accessibility. |

## Local GitHub CLI access

- On this Windows host, the offline sandbox cannot reach GitHub or read the signed-in GitHub CLI configuration. Run one direct `gh` command per `exec_command` call with `sandbox_permissions: "require_escalated"` from the first attempt.
- Existing command rules cover common read-only commands. GitHub writes follow normal approval review. If an escalated command fails, diagnose and report its actual error.
- Use the existing CLI sign-in. Keep tokens out of output and credentials out of the workspace. Leave authentication in place if a sandboxed command reports “Access is denied.”

## Architecture and data rules

- Use relative `/api/v1/` routes from one Next.js browser origin. Both servers bind to loopback. Next.js forwards the application API to FastAPI, which owns validation, run state and SQLite writes.
- Treat request text and CSV cells as inert local data. Keep supplied content out of URLs, errors and operational logs. Render stored request evidence as plain text and resolve evidence downloads through the installed index.
- Run manual, simulation and bulk analysis through the same inference core with training-fitted preprocessing and the installed versioned class map. Use reference labels during evaluation. Select models on validation data and use the frozen held-out split for the final comparison and bundled simulation samples.
- Commit each saved request/prediction, its linked alert for a malicious verdict, and the saved receipt or run-item outcome in one transaction. Expose saved IDs and links after commit.
- Recover tracked submissions with the original key and bind each run to its input and immutable model identity. Reconnect to existing work on browser reload. After a backend restart, mark nonterminal work interrupted and retain committed results. New runs require explicit operator action.
- Keep observed counts, reference-labeled evaluation and benchmark results distinct. Match benchmark evidence to its bundle and model revisions before presenting it as current.

## Running and verifying

- Use checked-in application commands once their manifests and entry points exist. The repository at the verified revision contains specifications and planning tools.
- For docs changes, verify local links and edited examples or schemas, then run `git diff --check`.
- For implementation, use [API integration acceptance](docs/API.md#integration-acceptance) and [TRD verification and release criteria](docs/TRD.md#verification-and-release). The offline rehearsal requires all three trained models, inference parity, matching evidence, all three analysis modes and all five page outcomes. Check receipt recovery, exact alert-to-request linkage, and CSV upload and evidence downloads through the dashboard origin.

<!-- /bmad:context -->

## Agent skills

### Issue tracker

Issues and specs live in `alisameh05/Prism` on GitHub. Follow the [issue tracker workflow](docs/agents/issue-tracker.md).

### Triage labels

Prism uses the five default triage labels. Use the [triage label mapping](docs/agents/triage-labels.md).

### Domain docs

Prism uses a single-context layout. Read `GLOSSARY.md` at the repository root and relevant ADRs in `docs/adr/` when present. Follow the [domain documentation guide](docs/agents/domain.md).
