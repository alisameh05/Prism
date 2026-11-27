# Prism PRD planning rubric

The draft fits an initiative-level academic product and reflects the nine interview decisions. The most important edits make the five-page acceptance check explicit and keep the recommendation and final evaluation evidence easy to distinguish.

## Findings

1. **Medium · Testable · FR-6 and SM-3.** FR-6 currently checks whether the operator can navigate to each page. AC-18 requires the pages to function. Link FR-6 to the five page outcomes in Experience and platform and add an offline acceptance check for each. Preserve the confirmed UJ-1 sequence, which need only showcase the main path.
2. **Medium · Decision-ready · SM-1.** Label the data split for the macro F1 ranking and each metric that accompanies the recommendation. Place the final held-out test benchmark under its own label so a reader can tell which figures drove selection and which evaluate the final models.
3. **Low · Honest scope · MVP scope and OQ-9.** Record the baseline training evidence that triggers the representative-subset fallback, along with its selection procedure, per-class counts and shared test split identity. Keep laptop budgets and numeric model targets open until baseline evidence is available.

## Dimension ratings

| Dimension | Rating | Rationale |
| --- | --- | --- |
| Decision-ready | Strong | The academic purpose, mandatory scope, evaluation strategy and integration gate are clear. |
| Earned | Strong | A single student journey and brief definitions serve the readers and fit the work. |
| Testable | Adequate | The offline run and benchmark evidence are checkable. FR-6 needs a functional check tied to each page outcome. |
| Honest scope | Strong | Priorities and non-goals are explicit, and implementation decisions have owners and triggers. |
| Usable downstream | Adequate | Stable IDs connect the demo, requirements and open items. Explicit split labels will make the benchmark contract easier to implement and verify. |

The template's done-when checks are otherwise met at this altitude. The draft traces the journey to requirements, describes submission boundaries, names the metrics that balance macro F1 and records the nine confirmed interview decisions. The standalone release scope and technical follow-ups are proportionate to a two-workstream academic project.
