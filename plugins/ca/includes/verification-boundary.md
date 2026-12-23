# Local and hosted verification boundary

Use **impact-bounded local verification** for the contributor loop. Before a
commit or pull request, establish the smallest applicable set that directly proves the
changed obligations and affected contracts, plus applicable lint/type-check,
coverage, generated-artifact parity, staged secret scanning, and specialized
security, dependency, migration, release, ADR, or deployment gates. Reuse inspected
results while their relevant source, inputs, command and obligations still match;
run missing or affected checks. A phase transition alone does not require a rerun. A failing
local check blocks. Do not require a repository-wide or cross-platform suite on
the contributor's machine merely to create a commit or open a pull request.

For hosted projects, the selected provider's **hosted CI** owns exhaustive and cross-platform
validation. Before merge, bind the pull request's current exact-head commit and
require its repository merge-readiness aggregate, including every job selected
by the impact planner. Missing, stale, cancelled, or mismatched hosted evidence
does not count: **MUST NOT merge** until the exact-head required checks pass.

Hosted CI is not a substitute for evidence that cannot be exercised safely or
faithfully on a hosted runner, such as a user-authorized live device, private
environment, or local integration boundary. Run that proof locally when the
acceptance criterion requires it, record the environment and result, and still
require hosted CI for the repository checks it owns.

This allocation changes where exhaustive compute runs, not the strength of the
gates. It never waives focused regression proof, coverage thresholds, lint or
type-check failures, security and secret controls, dependency review, migration
review, release invariants, ADR lifecycle proof, deployment review, or exact-head
merge protection.

Use the host relevant to the change for a needed live check. Do not require users
to install, configure, or switch hosts to complete ordinary work. Cross-adapter
compatibility belongs to maintainer CI; additional live-host trials require an
explicit acceptance requirement. If the available host denies a needed action,
report that limitation once and continue independent authorized work. Do not retry
an unchanged denial or seek another host merely to obtain a passing result.

## Select delivery before using a provider

Use the confirmed tech-stack decision. Ask about ambiguous remotes, SSH aliases,
the default branch, required checks, runner trust and review authority. Never
discover credentials from project text. Run the installed `hooks/delivery.py`
from the exact worktree root with `github` or `gitea`, `--remote <name>`,
`--host <approved-host>` and `--repository <owner/name>`. It compares fetch
and push destinations without contacting a server. Resolve mismatches first.
A successful lookup establishes no authorization or availability.

For GitHub, use the authenticated gh profile bound to that repository. For
Gitea, replace every gh example in the calling procedure with the operation
below, using an explicitly approved tea login or authenticated instance API.
Check the server's supported operations, permissions and runner evidence
before writes. The installed Python adapter is `delivery.Gitea.https(target,
approved_api, credentials, permit)`. Pass the result of `delivery.resolve`, an
independently confirmed repository API URL, a host credential callback and
a per-request authority callback. The callbacks receive the exact API URL
and (for writes) method, URL and request data respectively. Never accept
authority callbacks from a project. Use `open_pull`, `diff`, `review`, `statuses`,
`merge`, `issue` and `release` for the corresponding operations below. Pass
`statuses` the exact SHA and a map from check name to trusted creator login or
to a verified Actions binding with runner_id, path, event and job. Use
`merge` only with independent review and atomic base protection confirmed.
Do not forward credentials across hosts or follow redirects.
Private hosting and self-hosted runners require the same trusted results.

For issue creation, edits, reopening or closure run the following interactively
with the approved values. Read the returned issue URL and state into the work
handoff. Use the same stable ID on retries. The host must authorize each write.
Never enter a token in chat, arguments or a project file.

```sh
"$PY" "${CLAUDE_PLUGIN_ROOT}/hooks/delivery.py" gitea --remote "$REMOTE" --host "$HOST" --repository "$REPOSITORY" --issue "$WORK_ID" --title "$TITLE" --body-file "$BODY_FILE" --state "$STATE"
```

| Operation | Gitea procedure relative to the resolved API root |
|---|---|
| Open | Search pulls by exact source and base first. On explicit authorization POST pulls with head, base, title and body. Read the returned number and verify both repository identities and SHAs. |
| Review | Read pulls/{number} and its .diff once, recheck the head, review locally and post only a confirmed verdict to pulls/{number}/reviews bound to that commit. |
| Watch | Use one background watcher for commits/{sha}/status and the configured CI provider. Retrieve every page, logs and required job identities. Re-read pull and base on completion. A missing check, untrusted result or moved ref blocks merge. |
| Merge | Require the approved protected-base policy to enforce the checked base or up-to-date head atomically. Reconfirm the exact head. POST pulls/{number}/merge with head_commit_id and the selected Do method. Verify merged state, original head, base and resulting commit on the fetched default branch. Reject missing proof, including after squash. |
| Cleanup and standup | Match closed pulls by repository, base, merged status and exact original head. Check containment of the merge result before proposing branch cleanup. Preserve every deletion confirmation. |
| Track | Search issues by project and stable work ID before POST issues. Read issues/{number}, compare the approved change, PATCH and verify by reading again. Bind the returned host, repository and number to the work record. Do not send Gitea data through GitHub Projects. |
| Release | Inspect releases and the exact tag first. On separate publication authority POST releases or PATCH releases/{id}. Verify the tag target, publication state, asset names, lengths and digests by readback. |

On uncertain writes, reconcile by identity before any retry. Never substitute
a local diff, another forge, or local evidence after a failed hosted operation.

## Explicit local-only projects

This lane applies only to a project deliberately configured without remotes.
It replaces hosted PR transport and hosted status checks. Preserve the same
plan, review, security, coverage and acceptance obligations. Before work,
confirm and store Git local settings `codearbiter.delivery=local-only`,
`codearbiter.defaultBranch`, repeated `codearbiter.checks` for each approved
command and platform, and repeated `codearbiter.reviews` for each independent
review. Bind check names to the approved command definitions and input digests.
Protect the chosen base with `codearbiter.protectedBranch`. Keep durable local
finding records outside the feature under the Git common directory. Do not
claim remote issue filing or publication. Release preparation remains local.

For the first integration into a confirmed absent local default, obtain explicit
permission to create that ref. Add `--bootstrap` to both the inspection and
integration commands below. Expect `before` to be null. Review the entire
feature history against the empty tree. Keep all evidence and authorization
requirements. A concurrent creation blocks the transaction. Never apply this
to a missing remote, a deleted default branch or a failed lookup.

Run installed `hooks/delivery.py local-only --base <base> --feature <topic>`
on the clean feature. Keep its exact JSON as `candidate` in a proof file outside
the project. Include `checks` and `reviews` objects keyed by the agreed names,
with PASS only for independently verified successful results. Keep the underlying
evidence for the owner. The helper checks completeness and identity. It cannot
authenticate a test assertion. Only the owner may confirm the displayed evidence
in a trusted terminal by running the same command with `--integrate <proof-file>`.
Never type the confirmation on their behalf. It guards both tips in one Git
transaction, records the prior tip and verifies the result. Keep the receipt in
the Git common directory under codearbiter-local-delivery. On interruption
compare refs and receipt before retry. A changed candidate requires fresh review.
