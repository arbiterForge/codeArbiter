# Changelog — ca-codex

All notable changes to the **ca-codex** plugin are recorded here. Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and [Semantic Versioning](https://semver.org/). ca-codex is the OpenAI Codex CLI sibling to `ca`; the two version and release independently (ADR-0011), sharing one `.codearbiter/` store via the host-abstraction seam in `core/pysrc/`.

---

## [Unreleased]

## [0.30.0] - 2026-11-13

### Changed

- Scan staged files before the first commit and allow confirmed creation of a missing local default branch after verification.
- Confirm Gitea issue creation and state changes against the selected repository and verify the saved issue.
- Guide setup repair through branch protection and the first decision entry. Use active project policies in reviews.
- Synchronize unresolved setup questions and verify Gitea Actions results against the approved runner and workflow.
- Confirm changed declarations through the prompt hook and retire generated onboarding text on initialization.
- Resolve hosted delivery targets and support owner-confirmed local-only fast-forwards with a retained receipt.
- Report missing setup and verification declarations in doctor. Check history changes against the selected branch policy.
- Create the first direct decision entry and append later selections through the locked decision writer.
- Bind incomplete plan drafts to a ready specification and identify the owning record in readiness diagnostics.
- Check Git and native capabilities before scaffolding. Collect project decisions and verification declarations across new and existing projects.
- Support reviewed ADR batches and timestamped triage. Keep gate events in Git metadata, separate from tracked audit history.
- Improve command attribution, policy scope detection and staged dependency review.

- Reuse the validated worktree for automatic recovery scans, avoiding a second Git process within the existing one-second deadline.
- Keep protected Python stdin writes guarded when a PowerShell here-string body precedes its executor or a later command follows it.
- Bind audited binary security overrides to the complete staged candidate; reject reuse after text changes and reject old binary-only markers.
- Attribute task-lock ignore-rule initialization to its actual owner in generated init guidance.
- Refuse prefix-sibling paths before transcript healing or pruning; require a proper canonical descendant of the Claude home.
- Audit an attributable prior mode exit together with its new entry, preserving bounded replay and truthful uncertain-storage guidance.
- Refuse nonregular or changed legacy work files before bounded adoption reads, preserving existing archives and replay inputs.
- Invalidate a stale persona delivery record after an update failure; report when storage also denies invalidation.
- Preserve no-bytecode execution when SessionStart launches the detached updater.
- Document refusal of reused farm run IDs and direct retained-effect recovery to its receipts.
- Preserve a later user statusline replacement or removal when uninstalling a legacy installation with stale backup metadata.
- Separate recorded work progress from derived dependency readiness and independently verified checks, preserving identities, user stops and later edits across supported schema upgrades.
- Use shared current-mode, task-discovery, context-delivery and corrected-review helpers; reconcile interrupted workflow effects through their owning receipts.
- Preserve primary farm failures and bound recovery reads before consuming content; keep local implementation, installed qualification and publication outcomes distinct.
- Carry the current verifier-compatible ADR acceptance writer and LF-boundary ledger reader into the major candidate; retain immutable accepted source ancestry.
- Read current HTML knowledge records through the shared, identity-bound reader; preserve retained history separately and prepare the native reader before bounded Pi qualification steps.

### Fixed

- Avoid Windows version-discovery shell commands during installed native selection and dispatch; retain native architecture, binary identity and process guards.
- Detect changes beneath plain directory knowledge scopes, retaining exact paths, glob depth, sibling boundaries and unknown baseline state.

- Provide a credential-blind environment for selected local Git metadata reads while retaining ordinary hook environments and protected file-based configuration.

- Preserve newer user spinner choices during rollback and migrate legacy backup metadata without discarding its value.
- Suppress repeated fallback workflow recovery notices after the host records the notice as delivered.
- Inspect final check states after CI watching; cancelled checks and interrupted watches remain unverified.
- Classify malformed provider JSON at the transport boundary without hiding programmer errors.
- Keep independent mapped targets moving after expected provider read failures, while preserving pending intent, uncertain sends and completed targets.
- Allow independent read-only shell statements without weakening protected-file write guards; retain conservative handling for complex shell syntax and redirection.

## [0.26.9] - 2026-11-12

### Fixed

- Preserve Unicode line separators inside ADR lifecycle JSONL values during later writes and merge verification.

## [0.26.8] - 2026-11-12

### Fixed

- Ship the portable ADR acceptance writer and append-only correction path, with shared verifier-compatible bindings.
- Preserve correction replay and reject malformed uncommitted ledger suffixes.

## [0.26.7] - 2026-11-10

### Fixed

- Allow fresh initialization to preserve session-start markers instead of refusing an otherwise empty repository, while retaining fail-closed handling for unknown or unstable marker state.

## [0.26.6] - 2026-11-09

### Fixed

- Adopt shared-origin and long-title legacy work deterministically while preserving source snapshots, transaction safety, and explicit work identities.
- Accept only owner-produced one-item lifecycle compositions and reject ambiguous bindings, malformed stamps, and unrelated board edits.

## [0.26.5] - 2026-11-07

### Fixed

- Route the resident persona's override rule to the override procedure instead of restating it from memory; the restatement left out the locked append helper and the rule that the overridden action must not proceed unless its audit row lands.
- Stop the resident persona ordering the model to log mode transitions. The hook already records each `MODE:` row, and the mode token never reaches the model, so a model that obeyed would add a duplicate row to an append-only log.
- Make ops mode quote the arbiter routing rules it narrows as they now read, and state that safety-core's irreversible-action set is unchanged in ops mode; a bare "§6" there resolves to that set.

### Changed

- Cut the resident persona by about a fifth (arbiter mode, ~3,500 to ~2,700 estimated tokens on Claude Code; dangerous and ops modes by about an eighth). Host copies drop the persona files' maintainer header comments, and the arbiter body no longer restates rules that safety-core or `SPRINT.md` already carry in the same session. Every rule still applies; the ADR-required restatements and the resident destructive-operations list are unchanged.

## [0.26.4] - 2026-11-05

### Fixed

- Bind security and migration review markers to the exact worktree, index, staged paths, statuses, bytes, and required HEAD preimages so later changes cannot reuse an earlier approval.
- Give legitimate hook refusals a precise sanctioned continuation while keeping genuine security blocks fail-closed, and report Git read failures without exposing command arguments, stderr, or exception details.
- Harden audited binary overrides, append-only log publication, and protected-path parsing in the shared governance kernel.

## [0.26.3] - 2026-11-02

### Fixed

- Keep legacy board work readable when several rows share one `(from ...)` origin; shared-origin rows are counted as unkeyed and origin lookups on them refuse as ambiguous.
- State the compact `--gate` identifier format in `/ca:override` with examples; a descriptive gate name was refused by the audit helper and the override went unrecorded.

## [0.26.2] - 2026-11-01

### Fixed

- Use the active policy to classify approved runtime secret transport while preserving secret-sink restrictions.
- Correct literal-data, read-only search, copy-source, and index-only restore guard verdicts; preserve protected-write checks.
- Keep unrelated alphanumeric prose out of approval-code capture.
- Show unresolved work failures and executing payload identity in existing diagnostics and views.
- Preserve scoped authority and applicable review evidence across handoffs.

## [0.26.1] - 2026-11-01

### Added

- Coordinate mapped native work transitions with explicit tracker synchronization and retained remote readback.

## [0.26.0] - 2026-10-31

### Added

- Start new HTML projects with a portable native work identity at knowledge
  initialization; keep explicit Markdown and existing legacy boards selected.
- Retain stable work IDs through feature, fix and sprint work, and refresh a
  selected local overview with `work.py view <WORK-ID> --save`.
- Stage and reconcile explicit GitHub issue status updates for bound native work,
  with readback and a recorded conflict when the observed remote status changes.
- Adopt an existing correlated GitHub issue without creating a duplicate.
- Keep newly discovered context gaps as candidates and route selected promotion
  through the current work owner.
- Show observed and intended GitHub issue status in the derived work view.
- Summarize recorded code-map components and interfaces on the derived project page.
- Record a bounded GitHub PR observation on selected work while keeping local progress, checks and issue sync distinct.

### Fixed

- Require the selected work file in a merged PR's changed-file list before
  releasing a contingent GitHub effect.
- Support selected legacy work rename, attachment, and reopen through the
  identity-bound board writer; keep PR views clear about unverified delivery.
- Exclude scaffold instructions and fenced examples from selected legacy work adoption.
- Keep scaffold documentation out of legacy startup counts and work listings.

## [0.25.2] - 2026-10-31

### Fixed

- A read-only `sed` on an ADR or audit log is no longer blocked as a
  write; `sed -i`, `--in-place` and `w` commands still are.

## [0.25.1] - 2026-10-31

### Added

- Inventory legacy task boards for selected native work adoption and expose
  bounded, selected work context with GitHub issue synchronization.

### Fixed

- Preserve board bytes through journaled adoption and reject old board writes
  after cutover.

## [0.25.0] - 2026-10-30

### Added

- Render a bounded, read-only native project work page with links to canonical
  work records and separate progress, check, delivery, and tracker labels.
- Group native work into optional cycles and render bounded cycle summaries
  without copying work items or asserting remote delivery.

### Fixed

- Report native or mixed work ownership during legacy board drift checks.

## [0.24.0] - 2026-10-30

### Added

- Route selected work, archival, and initialized Markdown acquisition through
  the owning local work store.
- Render a bounded, derived HTML overview for one native work item.
- Keep derived views outside canonical artifact ownership and leave checks
  unknown until their evidence is recorded separately.

### Fixed

- Keep the legacy task count when the native work directory is empty, and
  review harvested work before it joins a commit.

## [0.23.0] - 2026-10-30

### Added

- Expose the local work-system journey through the Codex host, including
  stable IDs, selected context, bounded lists, and retry-safe origin links.
- Keep existing Markdown boards authoritative until a project selects native work.

## [0.22.5] - 2026-10-30

### Fixed

- Detect unignored runtime markers before verification is armed, preserving
  the native completion workspace drift boundary.

## [0.22.4] - 2026-10-29

### Fixed

- Validate artifact pages before model reads, distinguish fingerprint probe
  failures, and bound unreadable release-evidence diagnostics with a distinct
  invalid UTF-8 result.
- Keep fresh legacy context approval from arming an unrelated artifact action.
- Align the Codex host identity and npm package version with its release
  manifest so installed hooks authenticate the package.
- Treat a staged selected untracked Tribunal input as source drift while
  retaining separate diagnostics for failed fingerprint probes.
- Reject overlapping filtered artifact pages. Treat a changed Tribunal scope,
  declared evidence set, or committed source revision as drift even when a later
  evidence probe fails.

## [0.22.3] - 2026-10-29

### Fixed

- Artifact diagnostics identify the affected path and preserve a bounded error
  field. Saves and legacy cutovers enforce catalog limits before writing.

## [0.22.2] - 2026-10-24

### Fixed

- Recover a stranded Tribunal write lock only after confirming the exact lock
  digest and that no writer holds the run guard. Preserve the old lock as an
  archive and refuse recovery when the source-bound audit state has drifted.
## [0.22.1] - 2026-10-24

### Fixed

- Gate-event logging refuses linked or redirected destinations and records line breaks as escaped text.

## [0.22.0] - 2026-10-24

### Added

- Project context can now live as native HTML knowledge records:
  `.codearbiter/context/<name>.html` for the five context documents and
  `.codearbiter/decomposition/project.html` for the greenfield interview.
  Each record has a stable ID, a basis (`user-reported`, `source-observed`,
  `inferred`, `proposed` or `unknown`), cited sources and the paths it
  governs. New scaffolds use this format; ``$ca-init` --format markdown` keeps
  the Markdown layout.
- `hooks/knowledge.py` reads and changes records: `relevant <paths>` returns
  only the records that govern those paths, `promote` adds an approved work
  item to the task board once, `stale` lists records whose cited files
  changed, and `merge-conflict` resolves a Git conflict record by record.
- `task-context` now carries the knowledge records relevant to a task's
  paths, with one explicit link hop. A damaged knowledge document is
  reported without hiding the others.
- `knowledge.py convert` prepares empty HTML documents and lists Markdown
  sections with a fingerprint token. The agent records their meaning and maps
  every section to saved records or notes; `convert --finish <token> --coverage
  @checklist.json` refuses changed sources or uncovered sections, then switches
  formats in one journaled transaction that retains the original bytes.

### Changed

- The greenfield interview saves each question and answer as it happens and
  resumes with the open question that matters most, instead of restarting a
  fixed sequence. Initialization checks that the documents exist and parse;
  open questions no longer prevent it.
- Repositories that keep the Markdown format follow their unchanged
  `context-creation` and `decompose` procedures, now in each skill's
  `references/markdown-format.md`. Nothing converts without an explicit
  `convert` workflow.
- `knowledge.py promote` and `taskwrite.py add --from` no longer re-promote
  work that is already done or archived.

## [0.21.0] - 2026-10-23

### Removed

- Remove the `$ca-btw`, `$ca-commands`, `$ca-metrics` and `$ca-preview` commands.
  They carried maintenance cost without advancing agentic development. Ask
  questions directly instead of using `$ca-btw`. The plugin's `COMMANDS.md`
  still lists every command. The SessionStart briefing no longer points to
  a catalog command.

### Changed

- The command compatibility policy now allows a command to be removed in a
  minor release when this changelog records the removal under "Removed". It
  previously required a separately approved major release. The generated
  command catalogs publish the new `removalRequires` value and no longer
  carry the `retainThrough` and `earliestRemoval` fields. This is the
  maintainer's decision of 2026-10-23.

## [0.20.7] - 2026-10-21

### Fixed

- Keep ordinary uppercase instructions such as `Approve DATA migration` out of
  artifact reply capture unless that all-letter code belongs to a retained
  request. Genuine coded replies and mismatch protection remain intact.
- Recognize verifier authority only from the actual wrapper invocation, not
  inert PowerShell data mentioning its filename.
- Permit bounded literal read-only Python diagnostics using isolated `-I`
  stdin input and literal `git show HEAD:<protected-path>` or `Path` reads.
  No arbitrary script, subprocess, shell expansion or write exemption is added.

- Ordinary approval, sprint, prerequisite, and reconciliation instructions no longer enter legacy reply-code capture. Historical requests and actual host permissions retain their checks.
- Bounded literal JSON sent to the installed read-only diagnostic validator no longer triggers protected-state write guards merely by citing source paths. Ambiguous or executable shell forms remain guarded.
- Explicit staging in a multiline batch no longer borrows flags from later commands. Every staging command retains wildcard, directory, continuation, and working-directory checks.
- Explicit draft source refreshes now preserve started work and historical evidence instead of requiring an untouched initial approval pair. Source and plan revision checks and historical approval boundaries remain intact.

## [0.20.6] - 2026-10-19

### Fixed

- Engine model-validation errors now name what the schema accepts. A closed-enum refusal lists the allowed values (for example, applicability `mode` accepts `"conditional"`, `"unconditional"`, `"invariant"` and `"not_applicable"`), and an unknown key lists the record's allowed fields. Before, both said only that the value was refused, so the accepted spelling had to be found in the schema files. The list stays within the 512-byte public diagnostic limit.

## [0.20.5] - 2026-10-19

### Fixed

- The H-05 (audit logs), H-11 (ADRs) and H-18 (`CONTEXT.md`) shell guards blocked any interpreter command that merely named a protected path, so a read-only `python -c` read, an issue body citing the path, or an `ArtifactClient` request whose record text named an audit log was refused as a write. Their interpreter legs now block only when the command shows write intent after the interpreter (a write, delete, copy, move or in-place edit call, a non-read `open` mode, PowerShell content cmdlets, or dynamic execution such as `exec`, `eval` or `subprocess`), or when the interpreter is handed a script or module argument. H-18 also lets a `sed` without `-i` or a `w` command read `CONTEXT.md` (#997, #911).

## [0.20.4] - 2026-10-19

### Fixed

- On Windows the artifact bridge read its binary's architecture through `platform.machine()`, which asks WMI and then the `PROCESSOR_*` environment variables. A read-only sandbox can block WMI and strip that environment, so reads failed with `UNSUPPORTED_PLATFORM: unsupported architecture`. The bridge now asks the kernel (`IsWow64Process2`) for the native machine, consults no environment, and still fails closed when the OS gives no answer (#986).

## [0.20.3] - 2026-10-19

### Fixed

- Evidence snapshots open each bound farm projection once, from the walk's own read, and no longer list directories ahead of the walk when farm bindings exist. A stale binding no longer opens its projection twice (#962).
- A snapshot re-checks a cached directory anchor against its parent's current entry each time it reuses it, and caps the anchor cache at 512 handles so a very wide root policy fails with `MAX_INPUTS` instead of exhausting file descriptors (#962).
- On macOS the store opens files and directories non-blocking, so a FIFO planted in place of a listed file is refused instead of hanging the scan (#962).
- Git membership probes drop environment-injected Git configuration (`GIT_CONFIG_PARAMETERS`, `GIT_CONFIG` and `GIT_CONFIG_KEY_n`/`VALUE_n` pairs) except the bridge's resolved `core.excludesFile` (#962).
- A root below the top level of an enclosing Git work tree, such as a monorepo package, now uses that work tree's membership scoped to the root instead of reading every file from disk. Ignored files there no longer count as inputs, so existing receipts for such roots go stale once. A root the enclosing work tree ignores fails closed (#962).

## [0.20.2] - 2026-10-18

### Fixed

- On Windows, verification through an npm workspace intermittently failed with `UNSUPPORTED_EXECUTABLE: nested npm launch qualification failed`. The qualification probe ran npm with a minimal environment, so a fresh npm profile also made a registry update check, which could exceed the probe's 15-second limit or print a notice. The probe now disables npm's update notifier and stays offline.

## [0.20.1] - 2026-10-18

### Fixed

- A plan could claim verification coverage for a task path under `.git/`, although the evidence snapshot never hashes `.git`. Such paths now report `UNCOVERED_INPUT` (#908).
- On Windows, a directory junction inside the repository was not refused by the store's link checks, because current Go reports junctions as irregular files rather than symlinks. Junctions are now refused like symlinks (#909).

## [0.20.0] - 2026-10-18

### Added

- A new `init-store` engine operation creates a checkout's local artifact store metadata on purpose, and only that. On Windows, a fresh clone or worktree reports `NO_LOCAL_STORE` on every read until the store exists; the host bridge now runs `init-store` once and retries the read once, so `/feature` and `/sprint` resume work in a new checkout. Reads themselves still never write, and a read-only checkout still gets `NO_LOCAL_STORE`.

## [0.19.1] - 2026-10-18

### Fixed

- A spec whose design had only one sane approach recorded its SMARTS rationale with not-applicable filler for every rationale part, because the rationale convention listed all parts unconditionally. The convention now applies the multi-part rationale only when a comparison ran; a single-option choice records exactly one block, its one-line statement and reason. Found by a live `/feature` run.
- The SMARTS rationale convention and the spec-compliance reviewer no longer describe the rationale as belonging to an "approved" spec, since 3.0.0 retired spec approval.

## [0.19.0] - 2026-10-17

### Added

- SMARTS is now the six-lens design-quality rubric for material engineering solution choices, not only architectural variance. Workflows pick a depth (scan, comparison or delegated decision); SMARTS itself grants no approval and is not a command.
- A fifth verdict, `Unknown`, records missing evidence with its missing observation and whether it is decision-critical. A decision-critical `Unknown` blocks a strong recommendation and the selection of the option that carries it, and never stands in for user approval, a prerequisite or security authority. The engine validates the `smarts-plan-method/0.2.0` record while historical `0.1.0` receipts keep their four-verdict contract.
- SMARTS runs only where a material choice exists: brainstorming compares approaches when two or more are materially plausible (a single approach gets one line and no table), the `/feature` small lane scans only a material choice, `/fix` compares remediation strategies only after root cause, and refactor compares only distinct strategies. Writing-plans routes undecided design choices back to brainstorming, and verification checks the change against a recorded rationale for material invalidation only.
- Specs carry a concise SMARTS design rationale (`SEC-SMARTS`), and the per-lens historical detail loads lazily from `includes/smarts/lenses.md`.

## [0.18.0] - 2026-10-14

### Changed

- Keep routine artifact context assistive and smaller: move optional strict
  legacy receipt, approval, and recovery reference procedures out of the
  default artifact include. Load them only when an explicit proof/old-state
  consumer needs them. No artifact permission gate or model reviewer is added.

- Keep command-result applicability aligned with the exact referenced
  acceptance criteria and bounded task/shared source inputs plus known build
  controls. Distinguish `scoped_changed`, `scoped_unchanged` and
  `unassessed` without pretending that a partial fingerprint proves tests,
  shared imports or independent review.
- Record mixed 0.3.1/0.3.2 engine compatibility and fail-closed old-client
  behavior in disposable cross-binary fixtures; preserve historical files,
  receipts and post-upgrade edits rather than promising a destructive downgrade.
- Normal feature/sprint execution guidance uses advisory plan state and real
  checks instead of mandatory artifact approval codes or per-task reviewer fleets.
  Recorded-intent conflicts and material ADR supersession remain visible without
  becoming an additional permission protocol.
- Add read-only `task-context` to deliver one bounded task and its directly
  referenced criteria/dependencies/prerequisites without an evidence snapshot,
  reviewer dispatch, or persistent context ticket. Stale and oversized requests
  fail explicitly; this is not a host-qualification claim.
- Start the assistive state-engine overhaul in PR #983: native work tracking no
  longer requires artifact approval codes or context tickets.
- Record task-scoped prerequisite observations and completed implementation
  batches separately from verified acceptance, with compact symbol reads and
  human-readable HTML. New records use schema 0.3.2; historical reads retain
  their bytes and evidence.
- Native plan authoring no longer requires artifact approval or every future
  reviewer/verification adapter; generated planning guidance uses coherent work
  units rather than mandatory five-minute slices.
- Explicit batch reviews can select fresh passing reruns of still-reviewed work
  without recreating each task review. Original evidence remains distinct, and
  source/support/workspace integrity is still checked.
- Align runtime adapter identities and the second Codex package manifest with
  the unreleased candidate versions.
- Retire *unanswered* paired-approval and ARMED prerequisite prompts
  through existing internal helpers without obtaining another code; submitted
  pairs and confirmed prerequisites retain exact recovery, while old standalone
  approvals fail closed rather than guessing that no user replied.
- Retire unanswered legacy reconciliation prompts with an explicit superseded
  disposition, without a new approval code. Committed or uncertain attempts
  retain exact replay/recovery; no task state or evidence is forged by cleanup.
- Preserve ordinary task command results as bounded, caller-reported
  pass/fail/skip/unknown observations. Definition drift is visible, source
  freshness remains explicitly unassessed, and no review/approval is invented.
- Canonicalize macOS temporary-directory aliases before validating the native
  reconciliation root, retaining the existing unsafe-path/attempt refusals.
- This is an unreleased source candidate. Host-workflow conversion, full upgrade
  qualification, and publication remain tracked by the overhaul PR.

## [0.17.4] - 2026-10-13

### Fixed

- Fix task reconciliation for Unicode text while preserving armed requests and prompt-route integrity.

## [0.17.3] - 2026-10-13

### Fixed

- Validate new Codex native reviews against their evidence protocol instead of an exact host release. Accept additive host metadata while retaining identity checks and historical receipt contracts.

## [0.17.2] - 2026-10-12

### Fixed

- Allow initialized Windows artifact stores to be observed without write access (#971).
- Pin the repository, metadata directories, and lock file against replacement while preserving reader/writer exclusion. Missing or unsafe lock state refuses without initialization.

## [0.17.1] - 2026-10-12

### Fixed

- Reproduce normal ORT histogram conflicts in guarded legacy block resolution while preserving exact rendering and index/CAS controls (#968).
- Clarify unknown host qualification and complete the repository-scoped maintenance commands.


## [0.17.0] - 2026-10-10

### Changed

- Identify verification inputs by ship-set membership (ADR-0042): git index
  entries present on disk plus untracked non-ignored files within the plan roots,
  minus excludes. Outside git, membership comes from the filesystem; a failed git
  probe fails closed with `INPUT_MEMBERSHIP_UNAVAILABLE`, and an unmerged index
  fails closed until resolved.
- Exempt exactly `.codearbiter/gate-events.log` from snapshots. It is never
  counted and stays tracked as the audit trail; every other `.codearbiter` path,
  including `overrides.log`, still counts.
- Advance the verification-input manifest to `codearbiter.verification-inputs/0.2.0`.
  Receipts bound to a 0.1.0 manifest read as stale and must be re-verified.
- Open snapshot files through bounded handle opens and validate each evidence
  object at most once per operation. Raw reads are reused only up to a 64 MiB
  per-operation retained-byte budget, so past it an object can be read again;
  validation still happens once.
- Raise the `prompt-submit` hook timeout to 600 seconds so a long snapshot no
  longer times out the prompt seam (#931).
## [0.16.9] - 2026-10-12

### Fixed

- Repair initial draft-pair revision with an explicit authority-free rebind. Require both current source and plan identities, pending unevidenced tasks and an unchanged pair; preserve normal approval and native-host qualification gates.

## [0.16.8] - 2026-10-12

### Fixed

- Recognize normal verbose unittest rows for fully qualified required test
  identities. Preserve exact identity matching and refusal of duplicate,
  skipped, failed or missing required results (#955).

## [0.16.7] - 2026-10-12

### Fixed

- Restore reviewed legacy code-map metadata updates and explicit per-block Git
  conflict resolution with bounded helpers, preserving native ownership,
  stale-input checks, unselected text and the Git index (#967).
- Explain debug packet shapes and link the trusted schema and a synthetic
  unresolved example before one-shot validation (#951).
- Document brownfield host prerequisites before scaffolding, preserving
  containment, native approval and partial-state recovery gates. Unrestricted
  Codex desktop/Windows agents remain unqualified for context extraction (#950).

## [0.16.6] - 2026-10-10

### Fixed

- Use the shared bounded verification projection for typed-plan approval
  preflight, preserving full identity freshness, command and snapshot diagnostics,
  validation order and refusal before approval arming on incomplete delivery.

## [0.16.5] - 2026-10-10

### Fixed

- Bind native V2 reviews on Codex 0.162.0-alpha.2 to the parent session, turn,
  tool call, child identity and transcript. Refuse steering, stale associations
  and invalid completions while retaining the first child Stop as the result.
- Keep large verification contexts in immutable references with bounded result
  capacity, retaining the existing evidence limits and completion checks.

## [0.16.4] - 2026-10-10

### Fixed

- Retain native completion-review contexts by validated immutable reference
  and reserve result capacity before launch under the existing limits. Make
  the review prompt list both completion fields and separate obligations (#921).
- Fingerprint complete completion-review workspaces up to 1 GiB independently
  of the 256 MiB selected verification-input budget. Preserve full content
  hashing, freshness checks, and the 32 MiB member and 50,000 entry limits.
- Bind a native normalized completion closure during fresh verification so
  publishing its own evidence does not look like source drift. Retain raw
  before/after command checks, validated-output checks, and historical profiles.

## [0.16.3] - 2026-10-09

### Fixed

- Keep managed Git hooks working with a restricted PATH while preserving
  trusted executable identities, cross-host path resolution and stale-registration checks.

## [0.16.2] - 2026-10-08

### Fixed

- Recognize the scoped Pi package in shared workflow preflight and report its
  unavailable approval support without enabling the workflow.
- Preserve exact native Pi approval input bindings in the shared adapter while
  refusing ordinary prompt input and unqualified paired approval.

## [0.16.1] - 2026-10-07

### Fixed

- Reduce plan approval preflight latency by batching validated task reads.

## [0.16.0] - 2026-10-05

### Fixed

- Read multiple stale Git-hook registrations correctly on Windows and Unix,
  preserving enforcement by the current registered checker.
- Resolve a genuine legacy code-map merge conflict using the exact committed
  current version, preserving context protection, provenance and index entries.
- Preserve Git's configured trust policy during recovery and Tribunal inventory.
- Estimate Tribunal verification from average packet tokens plus the allowance,
  removing the extra factor of four.

### Added

- Carry thirteen Tribunal lens cards, including semantic-contract and change-closure,
  plus deterministic inventory and bounded evidence packets.

### Changed

- Bind resume to the reviewed source and preserve leads, verification results, and
  root-cause triage. Report completion leaves filing and optional telemetry pending
  until each is completed or explicitly skipped.
- Resolve review profiles from actual Codex capabilities. Use fresh host threads for
  serious-finding verification when available; record limited independence otherwise
  and retain unresolved serious claims as verification-required.

## [0.15.6] - 2026-10-07

### Fixed

- Wait up to 120 seconds (was 30) for the structured-artifact engine before timing out. On a
  large repository a whole-tree input snapshot takes about 30 seconds on Windows, so every
  verification, review publish and approval arm failed with `TIMEOUT`. Set
  `CODEARBITER_ENGINE_TIMEOUT` (seconds, up to 3600) to change the bound; a malformed value
  is refused rather than ignored. The bound is a wait limit only and relaxes no check.

## [0.15.5] - 2026-10-05

### Fixed

- Publish a review whose reply contains non-ASCII text (an em dash, accented or emoji
  characters). The authority adapter hashed the observation payload and producer
  result as ASCII-escaped JSON while the engine hashes raw UTF-8, so such a review
  failed with `OBSERVATION_UNVERIFIED`. Observation digests now use the engine's
  canonical form.

## [0.15.4] - 2026-10-05

### Fixed

- Prepare feature-author and reviewer context for existing native artifact IDs
  such as `ST-LS-LOOP-SPEC` without renaming them or weakening identity validation.
- Restore typed record reordering while retaining identities, execution history,
  and the approval requirement for changed plan content.

## [0.15.3] - 2026-10-05

### Fixed

- Keep host hook runtime markers out of review input snapshots, so an
  independent review no longer goes stale because the reviewer read files.
  Plans can no longer root verification inputs in, or claim coverage of, that
  marker directory. Review and verification requests armed by an older engine
  go stale after upgrading; re-arm them.

## [0.15.2] - 2026-10-04

### Fixed

- Keep prerequisite confirmations and reply codes valid for the same 24-hour
  window, and show the deadline when requesting approval.
- State the accepted reviewer finding severities so informational findings do
  not accidentally invalidate a review.
- Correct Pi approval guidance to describe the missing authority adapter.

## [0.15.1] - 2026-10-04

### Fixed

- Carry the shared Claude review-join fix in the vendored authority library. Codex
  review behavior is unchanged.

## [0.15.0] - 2026-10-03

### Added

- Add bounded repository-context writing, recovery, selective refresh and task-scoped
  delivery to feature, fix, test and review actors. Preserve human-owned project records.
- Require per-platform native receipts and cold installed candidate checks for context
  writes. Source builds stay disabled; live host contribution readiness is unverified.

### Fixed

- Preserve Unicode whitespace in activation frontmatter while requiring a real
  initialized marker outside fenced code and comments.
- Resolve nested source membership through anchored paths and synchronize the
  packaged adapter version with its release manifests.
- Preserve explicit gaps and account for retries, changed inputs and actor delivery
  without inventing current evidence or workflow authority.
- Validate diagnostic handoffs before repair or task follow-ups, preserving
  the caller's authority and checking that the evidence is current.
- Keep diagnostic outcomes, regression reuse and helper invocation consistent
  across the generated host packages.

## [0.14.12] - 2026-10-04

### Fixed

- Evidence-context validation now accepts the native engine's literal UTF-8
  Unicode bytes while retaining canonical-byte, digest, and frozen-context checks.
  Approved task text with Unicode can reach verification and review.

## [0.14.11] - 2026-10-03

### Fixed

- Shared authority library: recovering an already-abandoned oversized review now reports
  `request was already abandoned` instead of a misleading binding failure. Carries the Claude
  Code 2.1.286 review-correlation fix (tagged `resolvedModel`, `SubagentHandback` reports),
  which applies only to the Claude host.
- The crypto/secret commit gate (H-09b/H-10b) no longer expires a recorded pass after 30 minutes.
  A pass now stays valid for exactly the lines it reviewed, in the files it reviewed them in,
  like the migration gate; any new, changed, or moved sensitive line still blocks until reviewed.

## [0.14.10] - 2026-10-03

### Fixed

- Native completion reviews receive the exact selected verification receipt,
  mapped worktrees and immutable supporting evidence. Task and scope acceptance
  reject missing, stale or mismatched completion bindings. Genuine native V1
  reviewer capture and existing pre-verification review ordering are preserved.

## [0.14.9] - 2026-10-03

### Fixed

- Named verification now supports a root npm script delegating once to a uniquely
  selected workspace runner. The declared root command remains intact, both npm
  argument boundaries are honored, and every inspected manifest is retained in
  launch provenance. Unsupported or ambiguous delegation fails before execution.

## [0.14.8] - 2026-09-27

### Fixed

- The statusline's git dirty-state probe no longer takes `.git/index.lock`. It is killed at a
  100 ms budget, and a plain `git status` killed while rewriting a stale index could leave a
  stale lock that blocked the next commit (reproduced: 5 of 200 renders at that timing, 0 of 200
  with the fix).

## [0.14.7] - 2026-09-27

### Changed

- Synchronize the shared hook core with the Claude statusline accounting rewrite (ca 2.23.0).
  Codex and Pi behavior is unchanged.

## [0.14.6] - 2026-09-27

### Fixed

- Keep reconciliation bookkeeping outside verification inputs so an unchanged
  workspace can be reconciled without locked-file failures or stale approvals.

## [0.14.5] - 2026-09-26

### Fixed

- Explain input-manifest entry kinds to independent reviewers so normative artifact
  identities are not compared with raw HTML hashes.

## [0.14.4] - 2026-09-26

### Fixed

- Count measured partial token usage toward proven budget overruns while keeping
  incomplete totals unknown; retain exact source identities without storing blobs.

- Retain strict HTML intent-response identity checks and per-document source healing.
- Bound oversized UTF-8 code-map diagnostics without rewriting human content.

### Added

- Internal closed scout-report decoding and test-owned observation accounting;
  onboarding dispatch and context-writing integration are not enabled by these helpers.

## [0.14.3] - 2026-09-26

### Removed

- Retire the `new-skill` command, `skill-author` workflow and bundled template,
  including generated host entries. This maintainer-approved compatibility break
  has no replacement alias; resource edits use the existing change workflows.

### Fixed

- Restore Codex CLI 0.145 review capture through an explicitly qualified native
  V1 interface, binding the child UUID and first result while rejecting steering,
  reused evidence and unsupported V2 launches.
- Recover pristine, never-launched Codex 0.13.11 review requests using their
  exact historical prompt, preserving all retained evidence and integrity checks.
- Select the exact Codex marketplace entry during installation checks, rejecting
  ambiguous, disabled or mismatched entries.
- Complete context-creation, decomposition and release entry ownership while
  preserving initialization aliases, operational procedures and dry-run limits.
- Redact complete multiline secret spans before formatting mutation diagnostics
  or truncating gate output for worker feedback.

- Consolidate `reconcile` under `decision-variance` with shorter discovery metadata
  and a private analysis card. Report-only and scoped requests avoid an unnecessary
  decision interview; prior choices and sprint method authority are retained.
- Preserve append-only history when reaffirming a stale architectural decision,
  and require ADR marker cleanup on controlled failure as well as success.
- Resolve ADR authoring markers through the same host project-root function as
  the ADR guards, retain that path for cleanup, and distinguish first-record
  directory creation from unreadable storage.

- Consolidate ADR authoring and read-only status under one concise owner; load
  authoring and acceptance details only on demand, preserving explicit entries
  and full-stem identity without creating records during a status request.

- Consolidate tribunal, threat modeling, manual drift, post-merge cleanup and PR
  entry procedures under concise skill owners. Retain explicit entries and mode
  authority; select PR watch/cleanup before creation preflight and avoid wrapper
  reloads or repeated branch-fate questions for an explicit open-PR request.

- Generate debug and refactor entries from their owning skills, retaining all
  investigation and parity gates while removing duplicate routing policies.
- Clarify rendered farm context budgets and neutral rejection feedback in the shared
  private card; no new Codex backend or HTML farm support is introduced.
- Recover farm merge conflicts against a verified integration commit, retaining
  prior output and rechecking the current protected-test baseline.
- Cover connection and response-body failure lifecycles; clarify that unavailable
  mutation measurements warn independently of the measured-score threshold.
- Document bounded farm transport retries and task-local cooldown handling in
  the shared private card without enabling a new backend or HTML farm support.
- Clarify reported-versus-complete farm usage and rejected-response recovery in
  the shared private card; no Codex farm backend or HTML farm support is added.
- Keep built-in mutation nonzero exits as unclassified rejection evidence, not
  measured kills; preserve adverse bounds, diagnostics and autonomous review.
- Match whole, same-kind farm literals rather than substrings or conventional comments;
  retain existing rejection thresholds and name the actual small-file risk evidence.

- Document bounded built-in mutation screening and incomplete-evidence handling
  in the shared private farm procedure, without enabling HTML farm.
- Credit external farm mutation scores only from successful normalized stdout;
  preserve adverse failed-hook evidence and stop on unverified process cleanup.
- Isolate farm regression Git and subprocess environments from the invoking shell.
- Clarify retained-candidate farm qualification in the shared private procedure;
  no Codex farm backend is added.
- Synchronize shared runtime identity with the current candidate cohort and
  document the isolated farm evaluation contract in the private resource. This
  does not add a packaged Codex farm backend or enable HTML farm execution.

## [0.14.2] - 2026-09-26

### Fixed

- Native artifact reviews use a bounded prompt pointing to the full frozen
  evidence context. The adapter checks its canonical bytes and digest before
  launch and publication, so large source manifests no longer fill the prompt.
- Never-launched ARMED reviews can be abandoned without producing authority or
  losing their history, including bounded oversized requests from older adapters.
- Concurrent authority operations reject stale request writes, so a stale
  abandonment cannot erase a newer launch or receipt, and a stale launch cannot
  revive an abandoned request.

## [0.14.1] - 2026-09-26

### Fixed

- Reject unsupported plan verification commands and invalid input snapshots before
  ordinary or paired approval, with diagnostics for every affected task.
- Support exact Playwright JSON results and qualified simple npm scripts while
  rejecting duplicate, skipped, retried and ambiguous named results.
- Preserve literal Windows npm arguments through a pinned native Node/npm launch;
  bind collector and launch-file identities into engine-validated evidence.
- Handle single-quoted verifier paths explicitly and retain actionable input-size
  and exclusion errors.

## [0.14.0] - 2026-09-26

### Added

- Approve a structured artifact by typing a four-character code, for example
  `approve K7MQ`, instead of pasting a long token. The hook expands it to the
  exact armed reply, so the engine and recorded evidence are unchanged.
- On Claude Code, approve by clicking an Approve option in the host's own
  question dialog; the recorded origin names that seam.

### Fixed

- Replies with extra spacing, invisible characters, backticks, quotes or a
  closing period are no longer ignored; a reply that still cannot match now
  says why instead of failing silently.

## [0.13.18] - 2026-09-25

### Fixed

- Accept null diagnostics from successful HTML intent validation without bypassing
  invalid-spec, stale-read or issue-coverage checks; reject malformed collections.

## [0.13.17] - 2026-09-25

### Changed

- Promote Codex releases through the immutable `ca-codex-dist-v*` Git tag
  channel; npm publication of `@arbiterforge/ca-codex` is deferred (ADR-0040).
- Name the concrete per-host repair in the `CAPABILITY_MISSING` diagnostic.

## [0.13.16] - 2026-09-24

### Fixed

- Check the installed host's required HTML workflow resources and hook
  registrations before new full-lane authoring. Unsupported or incomplete
  hosts stop early without creating fallback artifacts; legacy Markdown and
  the inline small feature lane retain their existing behavior.
- Include complete LICENSE and Go runtime notices in every installable
  governance-plugin subtree and verify their exact-source package bytes.

## [0.13.15] - 2026-09-24

### Changed

- Vendor the shared authority adapter with Claude Code verification and review
  seams and the `claude-review/0.1.0` engine profile. This package's own
  authority behavior is unchanged; the Claude-only reviewer charter is excluded.

## [0.13.14] - 2026-09-24

### Fixed

- Publish the exact qualified Codex payload as `@arbiterforge/ca-codex`, verify
  its registry integrity and provenance, and only then point the protected
  marketplace channel at that exact version.
- Cold-install the public npm package through real Codex marketplaces at both
  supported host boundaries and require its installation-pinned artifact engine
  to answer capabilities before the release and marketplace channel can advance.
- Keep source-development host checks distinct from qualified consumer-package
  checks so the checkout's intentionally absent promoted binaries are not
  mistaken for a release-package failure.

## [0.13.13] - 2026-09-24

### Fixed

- Correct first-release re-entry after a declaration lands through a normal
  merge, squash, or fast-forward. An empty adoption-bounded payload window
  now requires an explicit confirm-or-replace decision, never silent widening.
- Require successful release-tree inspection and empty porcelain output at
  every direct clean-tree gate. Failed or timed-out probes stop before the
  next operation instead of being mistaken for a clean tree.
- Exercise the installed release guards and declaration/ledger re-entry with
  real consumer histories, and distinguish partial fixtures from full journeys.

## [0.13.12] - 2026-09-23

### Fixed


- Add one-reply initial HTML sprint approval and explicitly delegated SMARTS
  task-method revisions, with native atomic recovery and unchanged acceptance gates.
- Generate commit and new-skill public entries from the complete owning
  procedures, retaining their private routine paths and exact gates.
- Preserve the caller's coherent sprint scope and required spec-to-plan
  continuation without manufacturing method-selection approval questions.
- Distinguish initial artifact approval from existing delegation and require
  the current qualified host-owned authority path; no new host support is implied.
- Keep complete authored HTML checkpoint membership across resume and review,
  without adding attended execution pauses to autonomous sprint work.

## [0.13.11] - 2026-09-23

### Fixed

- Produce verification and independent-review authority from supervised,
  host-observed work instead of caller-selected success claims, including
  durable interrupted-attempt recovery and explicit task reconciliation.
- Bind ordinary marketplace installation to the same immutable assembled
  payload qualified by the release archive.
- Corroborate real Codex verifier completions, freeze all supported workspace
  entry types, and recover interrupted reconciliation without duplicate writes.
- Use the dedicated publisher credential for protected distribution tag pushes.
- Reject recovery from partial commits or changed workspace parents, and keep
  interrupted retry instructions tied to the original request.

## [0.13.10] - 2026-09-22

### Fixed

- Resolve cross-host git-hook path-form races (ADR-0038): the shared registry
  and its generated pre-commit/pre-push shim now translate between
  Windows-native, Git-Bash/MSYS, and WSL drvfs path spellings; the installer's
  two-phase shim write is lock-serialized and rolls back on a partial
  failure; a foreign-spelled trusted identity now produces a diagnostic
  instead of a silent exit.

## [0.13.9] - 2026-09-22

### Fixed

- Route understood requests to the existing workflow without compulsory
  command syntax; keep questions and draft-only requests non-mutating.
- Recover ordinary quality failures inside an approved sprint through
  the original gates and current typed evidence, without adding routine
  user checkpoints or expanding authority. HTML farm remains disabled.

## [0.13.8] - 2026-09-22

### Fixed

- Bound the internal release-tree Git status probe with a timeout so it
  reports an actionable failure instead of hanging or being mistaken for a
  mutation (#627).
- Disambiguate `releasehash`'s overloaded exit code so malformed usage and an
  unknown target each report their own outcome instead of both reading as
  "never confirmed" (#627).
- Refuse a release baseline that does not resolve as a verified ancestor of
  the candidate's history, before any release edit, closing a silent
  version-retargeting gap (#570).
- Fail before any back-fill or release tracked-file write when the routed
  commit-gate's prerequisites or branch restrictions are unmet, and correct
  back-fill's "never again" claim to be checkout/file-scoped rather than
  project-global (#570).
- Make Back-fill declare and publish an operator-authored exact-SHA changelog
  reconciliation ledger before first-release re-entry, so published
  pre-footer history can release without rewriting commits or weakening the
  footer gate (#570).
- Surface `feat!`, `feat(scope)!`, and `BREAKING CHANGE:` commits with an
  explicit Breaking marker in composed release notes, and prefer the first
  breaking entry for a major-bump headline (#570).
- Restructure the release skill's monolithic Phase-2 procedure into named,
  ordered, behavior-preserving substeps with an invariant-to-test
  traceability map (#623).

## [0.13.7] - 2026-09-20

### Fixed

- Add exact host-observed prerequisite confirmations for approved structured
  plans, including stale-state rejection and idempotent partial-failure recovery.

## [0.13.6] - 2026-09-20

### Fixed

- Reject projected merges that would strand an eligible ca-codex version, and
  preserve the exact main CI run that supplies its release trigger and package.

## [0.13.5] - 2026-09-19

### Fixed

- Route structured-artifact approval through host-owned prompts, issue one-shot
  receipts only after explicit user approval, and preserve the
  approval-evidence mode in packaged receipts.

## [0.13.4] - 2026-09-19

### Fixed

- `/ca:standup`'s archival sweep now creates its own dedicated chore branch
  before archiving anything and hands off to `/ca:chore docs`, instead of
  writing directly to `open-tasks.md`/`done-tasks.md` on whatever branch was
  current with no commit path at all (#573).
- `commit-gate`'s Phase 6 board-edit exemption no longer over-attributes an
  unconditional "any deleted entry is scope creep" rule to ADR-0008; a docs
  chore whose own Phase 3 classification is the board change is in-scope by
  that classification directly.

## [0.13.3] - 2026-09-18

### Fixed

- Default new full-lane feature and sprint work to qualified typed HTML
  specifications and plans while preserving exact-format legacy pairs and
  keeping HTML farm dispatch disabled.
- Bind the per-release live-host proof to an exact successful CI candidate and
  accept it after review-only commits only while canonical package bytes remain
  identical.

## [0.13.2] - 2026-09-18

### Fixed

- Preserve payload pathspec argument boundaries, validate Cargo manifests,
  establish first-release and zero-tag behavior before classification, and
  derive provenance identities from one remote ref snapshot. Preserve helper
  records as LF on Windows, reject ambiguous committed release notes before tag
  mutation, and bind hosted assets and automatic publication to the exact
  qualified changelog commit and manifest blobs.

## [0.13.1] - 2026-09-18

### Fixed

- Require a merged default-branch commit and green hosted exact-head evidence
  before release tag composition, and establish one POSIX shell before the
  portable workflow runs on Windows.

## [0.13.0] - 2026-09-17

### Added

- Ship the source-commit-bound structured-artifact Codex release archive plus
  exact-host cold-install and read-back gates. New full-lane work remains
  Markdown by default; typed HTML is available only as an explicitly requested,
  fail-closed pilot, and repository-directory installs remain supported partial
  installs when the native payload is absent.

## [0.12.3] - 2026-09-17

### Fixed

- `_hooklib.py`: `gate-events.log` no longer accumulates REMIND/WARN noise
  (shared core/pysrc change, synced via `tools/sync-core.py`). See the root
  `CHANGELOG.md` for full detail.

## [0.12.2] - 2026-09-17

### Fixed

- `pre-tool-adapter.py`: bound the routed guard (`pre-write.py`/`pre-bash.py`)
  invocation to a wall-clock timeout and kill it on expiry, instead of waiting
  on it forever. Closes the still-open half of #306: once a payload routed
  successfully, a stalled guard (or Codex itself dying mid-wait) left both the
  adapter and its child orphaned and resident indefinitely, observed
  accumulating to 45 stranded pairs (~1.15GB) over a workday.

## [0.12.1] - 2026-09-17

### Fixed

- `_cleanuplib.py`: follow-on fixes to 0.12.0's T-03 remediation, found by a further independent review after that fix had merged (shared core/pysrc change). See the root `CHANGELOG.md` for full detail.

## [0.12.0] - 2026-09-17

### Added

- `_cleanuplib.py`: adds T-03, the authoritative branch/worktree inventory (shared core/pysrc change, synced via `tools/sync-core.py`). See the root `CHANGELOG.md` for full detail.

### Fixed

- `_cleanuplib.py`: closes 3 blocking and 5 high-severity gaps an independent review found in T-03 as first merged (shared core/pysrc change). See the root `CHANGELOG.md` for full detail.

## [0.11.0] - 2026-09-16

### Added

- Add the disabled structured-artifact foundation, Linux and Windows recovery support, verified native bridges, descriptor-relative Unix installation, and generated Codex workflow guidance without adding a public command, agent, persistent tool, top-level skill, or eagerly loaded schema surface. The Windows developer installer and HTML farm dispatch remain fail-closed pending their respective release/integration qualification.

## [0.10.9] - 2026-09-17

### Fixed

- `core/pysrc/_cleanuplib.py`: closes 6 blocking and several high-severity gaps an independent review found in the T-03/T-04/T-05 cleanup-framework backend against ADR-0036's supersession gate (verdict: NO-GO on the backend as it stood). `execute_branch_deletion` now requires a `ProofResult` and refuses an unproven target outright; the force/atomic-delete path is unlocked only by `proof.method == "pr_delivery"`, never a caller-supplied flag; `evaluate_merge_proof`'s ancestry path is now repository-qualified; worktree occupancy is revalidated fresh at every mutation attempt; a claimed-successful delete is reverified before being recorded "applied"; a read failure is never folded into "branch confirmed absent"; the journal's retention bound now exceeds the proposal's own named 40-branch batch example. The journal file is renamed `.cleanup-journal.json` (was `.resources.json`). Still not wired into any live cleanup route -- that remains T-06's job.

## [0.10.8] - 2026-09-17

### Added

- `core/pysrc/_cleanuplib.py`: the cleanup-framework's shared decision and interaction vocabulary (T-02) -- typed `Scope`, `Target`, and `Decision` objects with explicit `unknown`/`error` outcome states, plus two pure classifiers: `scope_covers` (a scope never authorizes a resource kind or member it didn't explicitly name) and `required_confirmation_count` (how many new confirmations an operation needs, based only on its authorization source -- zero for an already-bound direct instruction, snapshot reply, or accepted work lifecycle; exactly one for an unauthorized proposal; always one more for an unresolved unique-content loss, regardless of how many). Not yet wired into any live cleanup route.

## [0.10.7] - 2026-09-17

### Added

- `core/pysrc/_cleanuplib.py`: a repository-bound operation journal and a guarded, revalidating branch-deletion executor for the cleanup-framework mutation backend (T-05, branch-deletion slice). The executor journals intent before mutating, revalidates a branch's tip immediately before every delete attempt (including the forced retry), refuses current/default/explicitly-protected/worktree-occupied branches, and reconciles any still-pending record from actual repository state rather than retrying blindly. Not yet wired into any live cleanup route. Worktree-removal guarding and filesystem-operation constraints are separate, not-yet-built increments sharing this same pattern.

### Fixed

- CI now runs the T-04 integration-proof evaluator's and T-05's own unit test suites (`test_cleanuplib.py`, `test_cleanuplib_mutation.py`) — both had been merged without a CI step invoking them, so they ran locally but were invisible to the pipeline.

## [0.10.6] - 2026-09-17

### Added

- `core/pysrc/_cleanuplib.py`: a repository-qualified integration-proof evaluator (`evaluate_merge_proof`) for routine branch cleanup. Proves a candidate branch tip's content landed on an authorized integration target via ancestry (no `gh` required) or an exact, repository-qualified PR-delivery record; tree-equality is accepted only as corroboration and never grants eligibility by itself. Not yet wired into any live cleanup route.

## [0.10.5] - 2026-09-16

### Fixed

- `core/pysrc/_standuplib.py`'s worktree inventory now captures lock state, detached-HEAD status, and the exact OID from `git worktree list --porcelain` output instead of silently dropping them; a locked worktree is now excluded outright from standup's hygiene-candidate list.

## [0.10.4] - 2026-09-16

### Fixed

- `includes/routing-table.md`'s Hard gate column had drifted behind already-shipped skill behavior: the standup row required per-item confirmation for every worktree removal even though `commands/standup.md` already permits one named enumerated group, and the post-merge-cleanup row named ancestry + `branch -d` only even though `skills/post-merge-cleanup/SKILL.md` already documents the PR-record squash-proof path and its restricted `-D` exception.

## [0.10.3] - 2026-09-16

### Fixed

- `marker_name_for()` now case-folds every path segment before encoding, matching `_canon`/`lookup_policy`'s existing case-insensitive registry comparison, so a differently-cased Write/Edit target no longer computes a marker name that was never minted (#624).

## [0.10.2] - 2026-09-15

### Fixed

- Keep exhaustive repository and cross-platform verification on exact-head hosted CI instead of requiring contributors to replay the full matrix locally before committing or opening a pull request.

## [0.10.1] - 2026-09-14

### Fixed

- Permit explicit changelog reconciliation only for exact published commits through a reviewed, default-branch-bound ledger while retaining strict failure for ordinary missing footers.

## [0.10.0] - 2026-09-13

### Added

- Support declared numeric release policies and exact verified asset inventories while preserving SemVer defaults and explicit publication authorization.

## [0.9.11] - 2026-09-13

### Fixed

- Continue active authorized work across startup, resume, and compact hook boundaries while retaining the idle-session command prompt.

## [0.9.10] - 2026-09-08

### Fixed

- Resolve genuine append-only audit-log conflicts through a fail-closed helper that preserves both branch histories and records the immediate H-05 authorization, with shared audit-path locks and a locked mandatory-override writer preventing concurrent row loss.

## [0.9.9] - 2026-09-07

### Fixed

- Use the same documented done-tasks template for initialization and first-use archiving, with byte-identical UTF-8 headers on Windows and POSIX.

## [0.9.8] - 2026-09-06

### Fixed

- Keep task-board lifecycles Git-clean by locally excluding the retained OS-lock sidecar during initialization, with an explicit repair option for existing repositories.

## [0.9.7] - 2026-09-06

### Fixed

- Distinguish ordinary return-code identifiers such as `rc2` from cipher configuration in the crypto/TLS commit gate.

## [0.9.6] - 2026-09-06

### Fixed

- Recover an unsettled mode-enter audit row on a repeated request instead of reporting an ineffective posture as a no-op.

## [0.9.5] - 2026-09-06

### Changed

- Correct privacy disclosures and align task archival documentation with the established standup-owned policy.

## [0.9.4] - 2026-09-05

### Fixed

- Upgrade earlier codeArbiter-managed Git hook shims after ownership-banner wording changes while preserving foreign hooks.

## [0.9.3] - 2026-09-05

### Fixed

- Select a history-preserving PR merge when ADR lifecycle evidence binds source commits outside the base branch.

## [0.9.2] - 2026-09-04

### Changed

- Synchronize the shared host kernel's adapter identity metadata with the Claude adapter version.

## [0.9.1] - 2026-09-03

### Fixed

- Prevent read-only filename searches from falsely triggering protected-state interpreter guards while preserving mutation enforcement.

## [0.9.0] - 2026-09-02

### Added

- Command discovery now groups the supported core lanes while retaining
  advanced operations and compatibility routes in the generated Codex catalog.
- Route, release-state, and inventory drift now fail closed against canonical
  source, with tag-only or unverified Releases rejected.

## [0.8.0] - 2026-09-02

### Added

- Accepted ADRs now have content-bound lifecycle records, sealed obligation
  sets, and evidence-derived implementation and verification states.
- Destructive-operation policy now uses one four-item registry with generated
  host parity and item-for-item enforcement.

## [0.7.9] - 2026-09-02

### Fixed

- Hook registration and doctor now bind every Git probe to the requested
  repository, resolve effective hook paths through Git, and fail closed when
  linked-worktree ownership cannot be proven.

## [0.7.8] - 2026-09-02

### Fixed

- Release-note reconstruction now accepts only exact changelog headings,
  rejects ambiguous `Unreleased` and duplicate sections, and reads the
  regular-file blob from the exact tag and repository root without inherited
  Git repository overrides or replacement objects.

## [0.7.7] - 2026-09-01

### Added

- Review and generic parallel batches now terminate at a read-only verdict
  aggregator, while checkpoint persistence remains a separate non-overwriting
  writer invoked only by the explicit checkpoint workflow.

## [0.7.6] - 2026-09-01

### Fixed

- The update notifier now ignores Claude, Pi, and sandbox tags, caches the
  `ca-codex-v*` series independently, and points users to Codex's native
  plugin reinstall command.

## [0.7.5] - 2026-08-26

### Added

- The installed Codex payload now ships the complete canonical set of 18 reviewer/author/scout charters, `agents/INDEX.md`, and generated dispatch policy with executable route-closure and role-policy checks.

### Changed

- Codex root handling now derives the package from the executing module, corroborates the host-native `PLUGIN_ROOT`, validates the internal normalized root, and fails closed on mismatch or containment violations.
- Pull-request, merge-queue, and release gates now bind the protected desktop receipt and attestation to candidate commit C, the attestation-only commit R, the synthesized merge payload, and squash-safe final-main bytes before a Codex tag can be created.

## [0.7.4] - 2026-08-24

### Fixed

- Linked-worktree commits now find fresh content-bound security and migration gate markers in the shared main-checkout marker root without redirecting Git or worktree reads away from the commit target.

## [0.7.3] - 2026-08-21

### Fixed

- Codex desktop wrapped execution now carries its explicit worktree directory to H-01. The branch guard allows an intended feature-worktree commit while continuing to block a direct commit on `main`.

## [0.7.2] — 2026-08-13

### Fixed

- Shared-core mode-plane fix: the orchestration mode is stored one file per session under `.codearbiter/.markers/mode.d/` instead of a single shared map, so two sessions sharing one `.codearbiter/` store — including a Codex and a Claude session — can no longer overwrite each other's posture. A session that had returned to `arbiter` could previously have `dangerous` reinstated by a concurrent write, still authorized by its own earlier audit row.

## [0.7.1] — 2026-08-13

### Changed

- `$ca-spike` now preserves only the committed findings file on the parent branch before it deletes the disposable spike branch. Exploratory spike code and spike commits never merge into implementation history.

## [0.7.0] — 2026-08-12

### Added

- Orchestration **mode plane** (ADR-0030): `arbiter`, `dangerous`, and `ops`. The injected persona is
  now `safety-core.md` plus the active mode's body, composed per turn, and the mode is flipped by a
  whole-prompt-anchored control token intercepted at the prompt seam with no model turn.
- `ops` mode: an advisory carve-out permitting in-channel work that starts, observes, or exercises a
  running system, keyed on the durable artifact produced. Anything mutating tracked files, the index,
  git history, or published state stays routed and refused.

### Changed

- `ORCHESTRATOR.md` is renamed `arbiter.md` and reframed as the arbiter mode's body rather than an
  always-on kernel. Its header records the former name so historical citations stay resolvable.
- Persona injection moved off `SessionStart` to the per-turn prompt seam; a once-per-session event
  cannot express a mid-session posture change. The startup block is now per-mode composable emitters.
- `dev` mode becomes `dangerous`: a general gates-off posture for any repository, with no
  maintainer-only env gate. No enforcement hook reads the mode, so every gate fires in all modes.

### Removed

- The `dev` and `arbiter` mode-entry commands. The mode bodies are the surface. The shared source
  catalog under `core/surface/commands/` drops from 40 to 38; Codex's own visible catalog goes 37 → 36,
  because each host excludes entries it cannot serve and a source count is never a host count.

### Fixed

- A compaction could silently clear a live mode, because the mode plane borrowed the legacy marker's
  owner record to decide whether it had seen a session before. It now keeps its own anchor.
- Mode and marker state resolved through two different roots in three places; in a linked worktree a
  transition pair could split across two audit logs, or a stale session go undetected.
## [0.6.2] — 2026-08-12

### Fixed

- Codex adapter: an explicit execution workdir is honored, so H-01's branch check reads the
  repository the command actually runs in rather than the process's own directory.

## [0.6.1] — 2026-08-08

### Changed

- Routine frontmatter carries `disable-model-invocation: true` on the nine chain-internal routines (inert on this host — routines are path-loaded prose) and JSON-quoted scalars per `_yaml_safe_scalar`; route sites cite explicit routine paths.

## [0.6.0] — 2026-08-08

### Changed

- Tribunal roster consolidated (ADR-0027): the eleven per-lens tribunal reviewer personas
  are replaced by one generic `tribunal-lens-reviewer` routine role dispatched once per
  active lens; lens cards under `routines/tribunal/references/lenses/` carry the mandates.
- Shared reviewer/author contracts extracted to `includes/reviewer-contract.md` and
  `includes/author-tdd-workflow.md`.

## [0.5.2] — 2026-08-08

### Documentation

- Backfilled 11 CHANGELOG sections that were missing when the manifest passed through them (`0.4.1`-`0.4.9`, `0.4.12`, `0.4.13`) — each composed verbatim from that commit's own `CHANGELOG:` footer. No functional change; this entry documents the CHANGELOG.md edit itself, which is why it required its own version.

## [0.5.1] — 2026-08-07

### Fixed

- `/ca:release`'s `--dry-run` no longer executes a declared `rebuild`/`generate`
  command — it previously ran the row's rebuild unconditionally, overwriting a
  committed build artifact despite promising not to write anything. Found and
  fixed by a required pre-tag blind agent-judgment exercise against the shared
  release-lib core.
- Phase 3's `resume_publish` path can now reconstruct release notes from the
  committed CHANGELOG via a new `changelog-section` CLI subcommand, instead of
  depending on a scratch file that does not survive a session boundary.

## [0.5.0] — 2026-08-07

### Added

- Recorded intent precedes autonomous scoring and spec shaping (ADR-0025),
  projected from the shared core: SMARTS Step 0 (scoped; arbitration surfaces
  exempt by name), the `ca-sprint` pre-approval intent read with the
  contradiction hard gate and stale-record valve, the pinned `intent:`
  sprint-log field, and the `brainstorming` routine's deferral-resurrection
  and accepted-ADR conformance checks. Index-first and fail-soft throughout;
  a repository with no decomposition record proceeds untouched. Codex ships
  no separate `agents/` surface, so the grader line lands via prose routines
  only; the cross-host pins live in `test_recorded_intent_surface.py`.

## [0.4.16] — 2026-08-06

### Fixed

- Corrected the 2.11.0 changelog entry's protected-state-registry description
  to name its three enrolled consumers instead of claiming it ships empty;
  the same stale claim in `_protectedstatelib.py` and `_bashguardlib.py` is
  corrected to match (shared `core/pysrc/` kernel).
- The release skill's Phase 3 release-notes command used bracket notation
  (`--latest[=false]`), which is prose shorthand and not runnable shell;
  split into the two runnable commands the surrounding prose already
  describes.
- Pre-flight's clean-tree requirement and the later rebuild step read as
  contradictory in isolation; added a note distinguishing the entry
  condition from the later, deliberately-reconciled exception.
- `medium-documents` was cited by bare name in the release skill's changelog
  step while every sibling include in the same sentence carries a full
  path; pathed it to match.
- `load_targets()` folded every unreadable declared-targets file into
  "absent"; added `UnreadableTargetsFileError` so the two cases are
  distinguishable (shared `core/pysrc/` kernel).
- The context-creation skill's single-target template omitted
  `latest-eligible: true`, disagreeing with the release skill's own
  back-fill detector for the identical shape.
- `row_assertions()` reported a blank `rebuild: ""` string as a declared
  command instead of "not declared" (shared `core/pysrc/` kernel).
- `select_release_target_by_name()` returned the bare string `""` for a
  pair with a blank NAME, outside its own documented result vocabulary
  (shared `core/pysrc/` kernel).

## [0.4.15] — 2026-08-06

### Fixed

- `run-pre-tag` now resolves a POSIX-compatible shell (Git for Windows' own `bash.exe`) to dispatch a target's declared `pre-tag` commands, instead of always dispatching through `cmd.exe` on Windows — so a row spelled `"$PY" <script>` (the #601 convention) now runs correctly on every platform, not just POSIX. A Windows host with no POSIX shell reachable at all now reports a distinct "could not run" diagnosis (exit 9) rather than misreading the absence as drift. This repository's own `.codearbiter/release-targets.md` `pre-tag` rows are rewritten from hardcoded `python3` to `"$PY"` now that the fix makes it portable (#602).

## [0.4.14] — 2026-08-05

### Added

- INDEX.md / routing-table.md consistency is now a CI-checked invariant instead of an authoring discipline: `check_routing_index_parity.py` fails the build when a skill/routine/agent is missing its INDEX row, an INDEX row points at nothing, or `includes/routing-table.md` routes to a name that does not exist — across all four generated surfaces. `skill-author`'s routing-integration phase now cites the check instead of re-stating the hand-verification it replaces (#592).

## [0.4.13] — 2026-08-05

### Fixed

- `/ca:release --dry-run` now really previews a release (target, derived version, changelog-footer check, resolved row) with nothing written, and writing-plans/brainstorming gain a mechanical citation backstop plus an explicit negative-judgment question so a spec criterion missed by both sides can no longer pass bijection silently (Closes #565, #566; shared `core/surface/` kernel).

## [0.4.12] — 2026-08-05

### Fixed

- Six governance rules that pin load-bearing release-skill doctrine are re-anchored so deleting the sentence they guard is now detected instead of passing silently (shared `core/pysrc/` kernel).

## [0.4.11] — 2026-08-05

### Fixed

- The git-level hook backstop (#161) could run from an arbitrarily stale host plugin cache — this plugin's own `0.3.0` cache predating the #279 sensitive-scan exemption resurrected that exact false positive, blocking a commit whose only "sensitive" lines were the crypto/secret gate's own machine-written audit rows. Each live host's session now records a content-addressed freshness heartbeat (`.git/codearbiter-hooksd/<plugin>.seen`) alongside its registered enforcer entry; the generated shim skips a registered entry whose heartbeat is missing or stale relative to a fresher registered sibling. `/ca:doctor` now surfaces a stale drop-in entry before it can produce a false block (#556).

## [0.4.10] — 2026-08-05

### Fixed

- The H-11 authoring-marker freshness window is now declared exactly once (`_hooklib.MARKER_FRESHNESS_MINUTES`) and imported by every enforcement flank (`pre-write.py`, `pre-edit.py`, `_bashguardlib.py`, `git-enforce.py`, `_protectedstatelib.py`), instead of five independently hardcoded copies of the same literal (#567).
- `_releaselib.py`'s unreachable `_PRERELEASE_MARKERS` dead code is removed (#568).

## [0.4.9] — 2026-08-05

### Fixed

- Linked-worktree sessions no longer lose a recorded security/migration gate pass, and the statusline palette test suite no longer depends on the developer's own accumulated `.codearbiter/` audit trail (shared `core/pysrc/` kernel).

## [0.4.8] — 2026-08-05

### Fixed

- H-05/H-11/H-18/H-22 close interpreter and lexical shell-flank bypasses; the Codex PowerShell audit-log append recipe no longer risks UTF-16LE corruption (shared `core/pysrc/` kernel).

## [0.4.7] — 2026-08-05

### Fixed

- Command/skill surfaces resolve the Python interpreter once by presence instead of a python3-or-python exit-code fold that could discard a helper's real verdict (shared `core/pysrc/` kernel).

## [0.4.6] — 2026-08-05

### Added

- `tdd`'s red gate now names and rebuts the four known excuses for skipping the failing test, and `skill-author`'s self-review enforces the evidence-lens authoring doctrine (shared `core/surface/` kernel).

## [0.4.5] — 2026-08-05

### Added

- The orchestrator persona is restructured on measured evidence — hard rules lead the document, a rationalization guard and letter-vs-spirit rule intercept gate-skipping, every user-facing ask leads with a recommendation and its strongest counter-case, a suspicious gate is diagnosed before any bypass, and startup instructions moved into the SessionStart briefing (shared `core/surface/` kernel).

## [0.4.4] — 2026-08-04

### Added

- The brainstorming skill now splits bundled ideas before refining, shapes the approach with a recommendation, decides routine parameters while asking genuine forks in full, and adversarially reviews its own spec before approval (shared `core/surface/` kernel).

## [0.4.3] — 2026-08-04

### Fixed

- The orchestrator no longer asks "did you mean" when it has already resolved the exact command and its complete argument — fully-resolved, non-destructive intent routes directly (ADR-0022 tier 1; shared `core/surface/` kernel).

## [0.4.2] — 2026-08-04

### Fixed

- Post-merge cleanup now proves squash merges via the PR record instead of STOPping on them, fast-forwards a stale local default before checkout, and standup can clear stale worktrees as one named group (shared `core/surface/` kernel).

## [0.4.1] — 2026-08-04

### Fixed

- Release lane: back-fill first releases clear the footer check, run-pre-tag distinguishes could-not-run from drift, and the version bump is mechanized via apply-bump (shared `core/pysrc/` kernel).

## [0.4.0] — 2026-08-01

### Added

- Protected-state registry (hook `H-22`): `.codearbiter/` files can be enrolled as `marker-gated`, `helper-only`, or `append-only`, enforced across the Write, Edit, and shell flanks. `release-targets.md`, `open-tasks.md`, and `done-tasks.md` are enrolled, one per policy.
- `taskwrite archive` moves a long-done task to `done-tasks.md`, writing the permanent record before removing from the board so an interrupted run cannot lose it.

### Fixed

- The shell flank's interpreter leg missed `py` and PowerShell, leaving it bypassable on Windows, and matched on the interpreter token alone — which blocked the sanctioned helper's own invocation whenever a task description named an enrolled file. It now requires an inline-code switch.
- Archiving moved only a task's top line, orphaning its `Desc`/`Boundaries` sub-bullets onto the following task, and removed every line matching the target, collapsing two identical done entries into one.
- An unreadable `done-tasks.md` was treated as empty, so a transient read failure rewrote the append-only archive from scratch and discarded every record.

## [0.3.7] — 2026-07-30

### Changed

- **`_hooklib` sheds activation, completing the #321 partition (slice 4 of 4).**
  The hook core finishes at **557 lines, from 1,263** - a 56% reduction across
  four slices. `_activationlib` now owns which Host the process runs under, where
  the project root is, and whether the arbiter is switched on, together with the
  two process-lifetime caches those answers share.

  `_HOST` is deliberately **not** re-exported: importing a mutable global binds
  its *value*, so a later `set_host()` would rebind it in the owning module and
  leave a stale copy behind forever. The accessors are re-exported instead, and
  a test proves both modules share one cache in both directions.

  `_hooklib` re-exports every name with a consumer, so the public surface is
  unchanged and parity rests on 1,185 pre-existing hook tests that did not move.

  No behaviour change.

## [0.3.6] — 2026-07-30

### Changed

- **`_hooklib` sheds its path-scope detection (#321, slice 3 of 4).** The hook
  core drops from 880 to 663 lines - **1,263 before the partition began**, so
  three slices have taken nearly half off the god module. `_scopelib` now owns
  which repo paths are database migrations (H-14), CI/CD workflow files (H-15),
  and deployment / IaC manifests (H-16), plus the security-controls.md reader and
  glob compiler they share.

  The cleanest seam of the four: this cluster referenced NOTHING from the rest of
  `_hooklib`, and nothing referenced it. Its only dependency was `norm_path`,
  already on the `_pathnorm` floor.

  `_hooklib` re-exports every moved name - including the private ones, which have
  real consumers - so the public surface is unchanged and parity rests on 1,185
  pre-existing hook tests that did not move.

  No behaviour change.

## [0.3.5] — 2026-07-30

### Changed

- **`_hooklib` sheds its protected-path classifiers (#321, slice 2 of 4).** The
  hook core drops from 1,050 to 880 lines - 1,263 before the partition began.
  `_protectedlib` now owns which repo paths are append-only audit logs (H-05),
  ADR decision files (H-11), the activation manifest, and the gate-marker
  directory. `repo_rel` joined `norm_path` on the `_pathnorm` floor, because it
  references no module symbol and the remaining slices need it too.

  Measured the same way slice 1 was: one outward reference, zero inward.
  `_hooklib` re-exports every moved name, so all consumers are untouched and
  parity rests on 1,185 pre-existing hook tests that did not move. The public
  surface is preserved exactly - nothing lost, nothing gained.

  No behaviour change.

## [0.3.4] — 2026-07-30

### Changed

- **`_hooklib` sheds its H-09b/H-10b sensitive-scan concern (#321, slice 1 of 4).**
  The 1,263-line hook core drops to 1,051. `_sensitivelib` now owns the crypto and
  secret detectors, the pinned security diff argv, the path-aware diff walk, and
  the digests that bind a recorded gate pass to the lines it reviewed;
  `_pathnorm` holds `norm_path` as the dependency floor beneath every path
  classifier.

  The seam was measured rather than guessed: the cluster referenced exactly ONE
  symbol from the rest of `_hooklib`, and nothing in the rest of `_hooklib`
  referenced the cluster. `_hooklib` re-exports every moved name, so all 59
  consuming files are untouched and behavioural parity rests on 1,185
  pre-existing hook tests that did not move.

  No behaviour change.

## [0.3.3] — 2026-07-29

### Changed

- **The support claim now separates what CI verifies continuously from what a
  human verifies per release (#408 AC-2, closed by scoping).** Proving a hook
  *fires* needs a turn, a turn needs a model, and a provider credential cannot be
  a required check on fork pull requests — so that half is manual by decision.
  The manifest says so explicitly and names `docs/codex-parity-testing.md` as the
  record, instead of implying continuous coverage.

  The runbook states the division and carries a machine-findable baseline marker,
  because the failure mode of "manual per release" is that it quietly becomes
  "manual once" — and it already had: the recorded baseline sat at ca-codex 0.2.4
  across four minor versions, and is now marked stale rather than read as current.

  A contract pins the distinction so it cannot erode back into an unqualified
  promise: the description must disclose the manual half and name the runbook, and
  the runbook must record both a Codex and a ca-codex version so staleness can be
  judged at all.

## [0.3.2] — 2026-07-29

### Changed

- **The supported-Codex claim now names the versions CI continuously verifies
  (#408 AC-1).** The manifest advertised `Codex >= 0.143.0; live-verified on
  0.144.1` while CI installed exactly one version, so the LOWER BOUND of the
  supported range rested on a single manual check from July. The required
  real-host lane now runs at both ends of the window - 0.143.0 and 0.145.0 - and
  a contract test derives the claim from that matrix, so bumping one without the
  other fails.

### Added

- **The real-host check verifies every declared hook has a script to run
  (#408 AC-3).** The existing check compared the installed hook manifest to the
  source manifest - and the install is a copy of that same source, so the two
  agreed by construction for anything source declared. Measured: a hook added to
  source with no script behind it left that check passing. Every
  plugin-root-relative script the installed manifest points at must now exist in
  the install, which is what makes a declared-but-absent hook visible. Still
  credential-free.
- **An advisory upstream-compatibility lane** installs `@openai/codex@latest` and
  runs the same host check, so protocol or plugin-install drift is reported
  rather than discovered at the next pin bump. Never blocking - an upstream
  release must not be able to fail a merge. It is already useful: `latest` is
  0.146.0 while the required lane pins 0.145.0, and nothing reported that.

## [0.3.1] — 2026-07-28

### Changed

- Projection of the shared surface change in ca 2.10.2: coverage figures are the
  union across a tree's supported hosts, and `tdd` Phase 5 requires the
  measuring host to be named (#521). No Codex-specific behaviour changed.

## [0.3.0] — 2026-07-12 — Shared-state concurrency hardening

### Added
- The projected review routine accepts an inbound pull request as its argument,
  reviewing code the operator did not write through the existing fleet (#80).

- `$ca-cleanup` (`post-merge-cleanup`): the already-merged branch transition —
  prove ancestry of the fetched default branch, classify leftover artifacts as
  unique / redundant / superseded, resolve each under its own confirmation,
  `--ff-only` onto the default branch, then `branch -d` the merged local branch.
  The remote branch is never touched (issue #308).

### Changed
- The projected release routine takes the target plugin as an argument and
  covers all four series, instead of documenting `ca` and leaving the siblings
  undefined. Shared-core change, projected to this host unchanged (#382).

- The projected release routine named two independently-versioned plugins
  instead of four, and told the reader nothing about how a `ca-codex` release is
  actually cut. It now names every tag series and routes a sibling release to
  the hosted `release` workflow's own lane, which carries the changelog-heading
  guard, the existing-tag classifier, and the published-release read-back that a
  hand-cut tag has none of (#382).

- ORCHESTRATOR §6 routes on understood intent rather than asking the user to
  retype a command it has already named, in three tiers, with everything
  irreversible or gate-bypassing held at the ask-once tier regardless of how
  clear the intent is (ADR-0022).

### Fixed
- The projected release routine names the latest-badge trap directly: a sibling
  must pass `--latest=false`, because omitting the flag lets GitHub default the
  badge to the newest non-prerelease.

- The shared guard and anti-slop libraries pick up the `git commit-graph`
  mis-gating fix (#485) and the line-wrap-boundary detector fix (#484). Both are
  core changes projected to this host unchanged.

- A session started inside a linked worktree no longer repoints the main
  repository's git-level enforcement at a worktree path that is pruned out from
  under it. The enforcer entry is shared through the git common dir, so an
  ephemeral plugin root used to overwrite the main repo's registration and leave
  it silently ungated. Refused now in both the producer and the caller; a stale
  but durable path is still refreshed (issue #441).
- The guard layer now normalizes a non-object hook payload to an empty payload
  at `read_input()`, so the adapter's shape check below is no longer the only
  thing standing between a valid-JSON non-object and an `AttributeError` out of
  a guard. The adapter's own refusal is unchanged and deliberate: it is a
  router, so a payload it cannot route is one it cannot prove safe, while a
  guard that cannot parse its own input takes the documented warn-and-proceed
  path. ADR-0020 records the asymmetry.
- The PreToolUse adapter validates the hook payload's shape before routing it.
  A valid-JSON but non-object payload (`null`, an array, a string, a number, a
  bool) used to raise `AttributeError` out of the adapter — exit 1, a traceback,
  and no allow/block decision at all — and an empty or syntactically invalid
  payload was handed to `pre-bash.py` unvalidated, where the guard layer's
  documented fail-open silently allowed the gated call. Every unroutable payload
  now takes one bounded path: the documented `decision: block` response at
  exit 0, with no guard dispatched — and that path is gated on the repo having
  opted in. codeArbiter stays dormant wherever `.codearbiter/CONTEXT.md` does
  not carry `arbiter: enabled`: the adapter short-circuits before any guard
  runs, so it now applies the same activation check the guards do and takes no
  action at all in a repo that never opted in. This also closes the same gap on
  the pre-existing incomplete-stream leg, which declined unconditionally.
- Tribunal runs recover cumulative usage from each exact Codex agent thread
  when its local session artifact is readable, and otherwise record an explicit
  capability or instrumentation reason instead of leaving `tokens_actual`
  unexplained.
- Prune metrics now separate model-visible context savings from file-only
  sidecar cleanup, preventing sidecar bytes from inflating the context-benefit
  decision or cold-cache nudge.
- Prune hooks ignore and repair malformed per-session state rather than letting
  invalid legacy values escape fail-open handling.
- Shared statusline ledger records use ownership-safe atomic shards, so
  concurrent host activity cannot discard session token/cost state.
- Linked-worktree branch metadata is parsed from Git pointer files instead of
  being reported as missing.
- Windows gate-event appends now retain every host-attributed line during
  concurrent Claude/Codex process bursts while permanent lock errors remain
  fail-open.

### Changed
- The generated shared payload includes the new palette and subagent-model
  statusline support for byte-parity with `ca`; Codex still exposes no
  statusline surface, as documented in `docs/parity.md`.

## [0.2.4] — 2026-07-12 — Codex hook-launch repair

### Fixed
- Registered one OS-specific command handler per event, removing concurrent
  interpreter fallbacks that produced spurious failures or conflicting allows.
- Widened the PreToolUse exec matcher to `Bash|shell_command|exec_command|unified_exec`
  so the exec gate fires for every tool name the host map classifies as EXEC; a new
  adapter-suite drift guard fails if the matcher and the tool map ever diverge.
- Raised the documented Codex support floor to rust-v0.143.0, the earliest release
  with source-verified structured `decision:block` handling. The live-verified
  baseline remains 0.144.1.
- Added a Codex-only PreToolUse adapter. It runs the byte-identical shared
  guards, converts their exit-2 verdict to Codex's structured `decision:block`
  response, and preserves the exact gate feedback across the Windows shell.
- Corrected `$ca-doctor` path resolution and remediation for ordinary Codex
  tool calls, which do not inherit the hook runner's plugin-root environment.

### Verified
- Codex 0.144.1 loaded the trusted plugin, injected the SessionStart persona,
  and blocked the live `$ca-doctor` probe with `[H-03]`. This satisfies the
  ADR-0011 promotion gate and removes the beta label.

## [0.2.1] — 2026-07-11 — Codex package validation repair

### Fixed
- Updated the Codex manifest and repository marketplace to the schema validated
  for Codex CLI 0.144.1, including complete interface metadata and explicit
  installation policy.
- Made generated Codex skill frontmatter valid YAML when descriptions or
  argument hints contain mapping punctuation.
- Added a pinned, executable package validator and CI coverage so packaging
  drift fails before release.
- Made gate-event appends a single append write, with a Windows byte-range lock,
  so simultaneous Claude and Codex blocks retain one host-attributed audit line
  per event without extending concurrency guarantees to RMW project state.

The plugin remains BETA until the ADR-0011 live-Codex verification gate passes.

## [0.2.0] — 2026-07-10 — Full command/skill surface (M3): standalone Codex support

Codex-only users are first-class (DECISION-0013, closes #287): the whole
governance surface now ships on this host, generated from `core/surface/`
templates by `tools/build-surface.py` (CI-gated against drift in both
directions).

### Added
- **37 user-invocable entry skills** (`skills/ca-*/SKILL.md`) — every `ca`
  command except the two ledgered exceptions (statusline, prune;
  `docs/parity.md`), including **`ca-init`: standalone opt-in** with no
  Claude-side install required.
- **22 orchestrator routine bodies** (`routines/`), the shared `includes/`
  references, `COMMANDS.md` catalog, `SPRINT.md`, and a generated
  `skills/INDEX.md` surface scan.
- **Codex-native persona.** `ORCHESTRATOR.md` is now rendered per host: this
  plugin's copy speaks `$ca-` skill vocabulary and points to
  `includes/codex-host-notes.md` (tool mapping, degraded paths, sandbox/git
  caveats) instead of duplicating the Claude wording byte-for-byte.

### Changed
- Manifest description: first-run is the `ca-init` skill; the previous pointer
  to the Claude-side `/ca:init` is gone (#259).

BETA until live-Codex verification (plan: `.codearbiter/plans/codex-support.md`).

## [0.1.0] — 2026-07-09 — Initial beta release

The second host: OpenAI Codex CLI enforcement core (ADR-0011 M0–M2).

### Added
- **Codex host adapter (`hostapi.py` / `_host.py`).** Normalizes Codex's native tool payloads (`Bash`, `apply_patch`/`Write`/`Edit`, `mcp__*`) to the same canonical per-file-op shape the shared `core/pysrc/` entries consume, including full `apply_patch` envelope parsing (Add/Update/Delete/Move, added-line extraction, CRLF-lenient, fail-closed opaque fallback).
- **Shared-core enforcement.** SessionStart persona injection, the PreToolUse exec gate (`pre-bash.py`, H-20 no-verify-commit block), the PreToolUse write gate (`pre-write.py`, H-05/H-11/H-18/H-19/H-21), and the PostToolUse scope-touch review (`post-write-edit.py`) run byte-identically to the vendored `core/pysrc/` copies via `tools/sync-core.py`.
- **Host-neutral audit staleness-warn.** The `UserPromptSubmit` audit-staleness check (CONFIRM-09) is registered on Codex; the Claude-format-only prune ENGINE is gated off via `has_prunable_transcript` (parity ledger: `docs/parity.md`).
- **Dual interpreter registration.** `hooks.json` registers every hook twice (primary `python3`/`python` per `command`/`commandWindows`, plus a probe-and-fallback entry), mirroring `ca`'s STUB-fallback design so a Store-alias stub or a missing `python3`/`python` on either platform cannot silently disable every Codex gate.

BETA until live-Codex verification (plan: `.codearbiter/plans/codex-support.md`).
