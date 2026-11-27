# GitHub issue tracker

Issues and specs live in `alisameh05/Prism`. Use the `gh` CLI from the Prism workspace. On this Windows host, run one direct `gh` command per escalated shell call. GitHub writes go through the normal approval review.

## Everyday operations

- Before the first issue write in a session, run `gh repo view --json nameWithOwner` and verify it returns `alisameh05/Prism`.
- Publish a spec or ticket with `gh issue create --title "..." --body-file <path>`.
- Fetch a ticket with `gh issue view <number> --json number,title,body,labels,comments`.
- List issues with `gh issue list --state open`, adding `--label` and `--json` as needed.
- Add a comment with `gh issue comment <number> --body-file <path>`.
- Apply or remove labels with `gh issue edit <number> --add-label "..."` or `--remove-label "..."`.
- To close a ticket, post the explanation first, then run `gh issue close <number>`.

## Sub-issues and dependencies

- Link child tickets with GitHub sub-issues using `gh issue create --parent <parent>` or `gh issue edit <parent> --add-sub-issue <child>`. If sub-issues are unavailable, add `Part of #<parent>` to the child body.
- Record blockers with GitHub issue dependencies using `gh issue create --blocked-by <numbers>` or `gh issue edit <child> --add-blocked-by <blocker>`. If dependencies are unavailable, add `Blocked by: #<number>` to the child body.
- A ticket is unblocked when every blocker is closed. For native dependencies, `gh api repos/alisameh05/Prism/issues/<number> --jq .issue_dependencies_summary.blocked_by` returns the open blocker count.

## Pull requests as a triage surface

**PRs as a request surface: no.**

If enabled later, use the equivalent `gh pr` commands to read, comment on, label, and close external pull requests. GitHub issues and pull requests share one numbering sequence.

## Wayfinding operations

- Use one issue labelled `wayfinder:map` for the map and link its tickets as sub-issues. If sub-issues are unavailable, use a task list in the map and a `Part of` line in each child.
- Label each child `wayfinder:<type>`, where the type is `research`, `prototype`, `grilling`, or `task`.
- Pick the first open, unassigned child in map order whose blockers are closed. Claim it with `gh issue edit <number> --add-assignee @me`.
- To resolve a ticket, comment with the answer, close the ticket, and add a short summary and link to the map's Decisions-so-far section.
