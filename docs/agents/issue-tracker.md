# GitHub issue tracker

Issues and specs live in [Quellisya/DafeiyuStudyPal](https://github.com/Quellisya/DafeiyuStudyPal). Use the GitHub CLI and pass `--repo Quellisya/DafeiyuStudyPal` on issue and pull request commands.

## Issues

- Publish a ticket or spec with `gh issue create --repo Quellisya/DafeiyuStudyPal --title "..." --body-file <path>`.
- Fetch a ticket with `gh issue view <number> --repo Quellisya/DafeiyuStudyPal --json number,title,body,labels,comments`.
- List tickets with `gh issue list --repo Quellisya/DafeiyuStudyPal --json number,title,body,labels,comments`. Use `--state` and `--label` to narrow the results.
- Comment with `gh issue comment <number> --repo Quellisya/DafeiyuStudyPal --body-file <path>`. Post any closing explanation as a comment before running `gh issue close <number>`.
- Apply or remove labels with `gh issue edit <number> --add-label <label>` or `--remove-label <label>`. Use the label strings in [triage-labels.md](triage-labels.md).
- Link a child issue upon creation with `gh issue create --parent <parent>` or after creation with `gh issue edit <parent> --add-sub-issue <child>`. For older CLI versions, use `gh api --method POST repos/Quellisya/DafeiyuStudyPal/issues/<parent>/sub_issues -F sub_issue_id=<child-db-id>`. If sub-issues are unavailable, add `Part of #<parent>` to the child issue.
- Record dependencies with `gh issue create --blocked-by <n>,<n>` or `gh issue edit <child> --add-blocked-by <blocker>`. For older CLI versions, use `gh api --method POST repos/Quellisya/DafeiyuStudyPal/issues/<child>/dependencies/blocked_by -F issue_id=<blocker-db-id>`. If issue dependencies are unavailable, use a `Blocked by: #<n>, #<n>` line in the child issue.
- Look up a numeric issue database ID with `gh api repos/Quellisya/DafeiyuStudyPal/issues/<number> --jq .id`. Read the open blocker count through the same endpoint using `--jq .issue_dependencies_summary.blocked_by`. A ticket is ready to start when every blocker is closed.

## Pull requests as a triage surface

**PRs as a request surface: no.**

When enabled, use the same triage states via `gh pr view`, `gh pr diff`, `gh pr comment`, `gh pr edit`, and `gh pr close`. To find external PRs, list open PRs with `gh api --paginate 'repos/Quellisya/DafeiyuStudyPal/pulls?state=open'` and exclude author associations `OWNER`, `MEMBER`, and `COLLABORATOR`. Issues and PRs share a number space. Resolve a bare number with `gh pr view` first, then `gh issue view` when needed.

## Wayfinding

- Create a map issue with the `wayfinder:map` label. Keep notes, decisions so far, and open questions in its body.
- Create one child issue per question with a `wayfinder:<type>` label. Link each child as a sub-issue. When sub-issues are unavailable, add the child to the map's task list.
- Pick the first open, unblocked, unassigned child in map order. Claim it with `gh issue edit <number> --add-assignee @me` before starting.
- Post the answer as an issue comment and close the child. Add a short summary and a link to the map's decisions so far.
