# Repository context and decomposition

Project context has five logical documents: **project**, **tech-stack**,
**coding-standards**, **security-controls** and **code-map**. Greenfield
decomposition (interview answers, intended architecture, phases and proposed
work) is one more. They are information for judgment, never permission: no
record grants, blocks or approves an action. Real user stops, host
permissions and the commit and release gates apply as before.

## Which format a repository uses

Resolve the interpreter once by presence
(`PY=python3; { command -v python3 >/dev/null 2>&1 && python3 --version >/dev/null 2>&1; } || PY=python`),
then run `"$PY" "${CLAUDE_PLUGIN_ROOT}/hooks/knowledge.py" format`. Every
`knowledge.py` verb below uses that same spelling and prints one JSON object.

- **html** (new scaffolds, and repositories converted with `convert`): the five
  documents are native HTML knowledge in `.codearbiter/context/<name>.html` and
  decomposition is `.codearbiter/decomposition/project.html`. Read and change them
  only through `knowledge.py`; never edit the HTML or its embedded JSON by hand.
- **markdown** (an unconverted repository): the documents are
  `.codearbiter/CONTEXT.md`, `.codearbiter/tech-stack.md`,
  `.codearbiter/coding-standards.md`, `.codearbiter/security-controls.md` and
  `.codearbiter/code-map.md`. Read them directly. Before *changing* context in a
  Markdown repository, offer the explicit conversion below; never convert silently.
  A user may keep the Markdown format: its documents, provenance and existing
  owner procedures keep working unchanged.

In both formats `CONTEXT.md` frontmatter owns activation and stage, and the
`<!-- migration-paths -->`, `<!-- ci-paths -->` and `<!-- deploy-paths -->` blocks
in `security-controls.md` stay the operative scope configuration. Knowledge text
never adds, removes or relaxes a control.

## Read only what the work needs

- `knowledge.py relevant <path> [<path> ...]` — records scoped to those paths,
  repository-wide commands, constraints and conventions, and one explicit hop of
  their links. Unrelated records are counted, oversized ones are named for a
  separate read, and a damaged document is reported without hiding the others.
- `knowledge.py read <doc>` lists a document's records; `read <doc> <ID> ...`
  returns exact records. `knowledge.py commands [--purpose test]` lists declared
  commands.
- `knowledge.py read <doc> --text` reads current narrative in the active format.
  HTML uses revision-bound native reads of active records; retained notes and
  retired records cannot substitute for current instructions. Empty current
  collections refuse the projection. `--commands-only` selects active HTML
  command declarations; legacy Markdown keeps its existing document text.
  Shared Python consumers use the same `knowledge.context_text` owner rather
  than opening a fixed Markdown filename or parsing HTML.
- A plan task's `task-context` packet already includes its relevant knowledge.

For a selected project work item, resolve the installed `hooks/work.py` through
`includes/helper-invocation.md` and read `work.py context <work_id>` once. The
result identifies the selected work and its attached spec/plan, but explicitly
reports `context_complete: false`; it is not a source or check result. If a
plan task is selected, use that plan's `task-context` with its current model
hash: it batches the task, referenced criteria, dependencies and path-scoped
knowledge. For work without a selected plan task, identify the actual source
paths from the work and current repository, then make one `knowledge.py relevant`
call with those paths. Read named omitted or unresolved records by exact ID
when needed. Do not scan every spec or plan to guess a match from a title.
Read existing open questions and relevant ADR headings index-first when a
decision matters; neither work context nor knowledge records replace those
owners. In a Markdown project, use its existing context documents directly.

A missing or unknown fact is a gap to note or ask about when it matters to the
task in hand, not a reason to stop unrelated work.

## Read security policy before a security decision

Every instruction to consult `security-controls.md` for policy uses this format
rule. First inspect `.codearbiter/CONTEXT.md` for `context-format: html` (or run
`knowledge.py format`). In HTML mode, run `knowledge.py read security-controls`
to list the complete document, then read **all current** `CTX-SECURITY-CONTROLS`
records by exact ID, or use `read security-controls --text` for their complete
current narrative. Read retained notes when provenance/history matters; notes
do not reinstate retired or withdrawn policy. Do not rely on `knowledge.py relevant` for a full
policy review. Also read the operative migration, CI and deploy scope blocks in
`.codearbiter/security-controls.md` when they apply. In Markdown mode, read the
full `.codearbiter/security-controls.md` directly. A file containing only scope
blocks is not the project's crypto, secret or boundary policy. A reviewer or
gate that requires a policy must stop if the selected document cannot be read
or if its required policy records are absent; do not treat an empty outline as
an approval. Cite the record IDs or Markdown sections in findings.

## Record what is true, with its basis

Each record has a `type` (`fact`, `command`, `constraint`, `convention`,
`component`, `interface`, `dependency`, `observation`, `identity`, `goal`,
`scope`, `exclusion`; decomposition adds `question`, `capability`, `phase`,
`work_item`, `decision`) and a `basis`:

| basis | use for |
|---|---|
| `user-reported` | what the user said or decided |
| `source-observed` | what you read in the repository; cite it in `source_refs` |
| `inferred` | your reasoned conclusion from evidence |
| `proposed` | a suggestion nobody has adopted yet |
| `unknown` | a gap; save it rather than guess |

`knowledge.py add <doc> --record '<json>'` adds one record (an identical record is
reused, so a retry never duplicates). A record needs `type`, `title`, `statement`,
`basis`, `scope` (`{"paths": [...]}`, empty for repository-wide), `related_refs`
and `source_refs`; a `command` record also needs `command` (`argv`, `cwd`,
`purpose`, `run_state`). Add a cited source first with
`add <doc> --collection sources --record '{"title", "type", "url", "locator", "note"}'`
(`type` such as `repository`; `url` may be null). `update <doc> <ID> --fields '<json>'` and
`retire <doc> <ID> --reason '<text>'` change one record; IDs never change. A
source-faithful passage that does not fit a typed record can be saved with
`add <doc> --collection notes --record '{"title", "text", "basis", "origin"}'`;
`origin` is `{"path": ".codearbiter/<source>.md", "start": 0, "end": <byte-end>}`
for the exact source span, or `null` when no source span exists. A note is not
an approval or operative scope rule. A
declared command keeps `run_state: unrun` until a run is actually reported. Never
record secret values. Decomposition owns intended architecture; the code map owns
what the code actually contains; the selected work owner owns task state; ADRs own accepted
decisions.

## Initialize, convert, promote, merge

- Greenfield or brownfield: `knowledge.py create-missing`, add the records you
  have, then resolve and confirm setup through the readiness interview below.
  Run `knowledge.py initialize` only after setup is confirmed. Unanswered
  background questions may stay `unknown` or `open`. A selected
  legacy board is validated; new native enrollment creates its portable project
  ID with the marker. Keep the returned ID in the enrollment commit before
  independent clones create their first work items.
- Markdown to HTML, only when the user chooses it: `knowledge.py convert`
  creates empty HTML documents and returns the Markdown files, their sections,
  and a fingerprint token. Read every section and add its meaning as sourced
  records or notes (up to 32 per `knowledge.py add` call); omit secret values.
  Map each returned section ID to its saved record or note references in a JSON
  checklist, using `[]` only for sections marked `content=false`. Run
  `knowledge.py convert --finish <token> --coverage @checklist.json`. Cutover
  refuses changed inputs, missing sections, and invalid references, then
  switches formats in one recoverable transaction. The journal retains the
  original bytes.
- `knowledge.py promote <WORK-ID>` sends a selected decomposition work item to
  the chosen native or legacy work owner once; a retry finds the same stable
  work ID even after completion or archival. Candidate records are not
  promoted automatically.
- A Git conflict in a knowledge page: `knowledge.py merge-conflict <path>` merges
  record by record and writes only when no record was changed on both sides.

## Readiness interview and repair

Run the installed `knowledge.py readiness --phase setup` after discovery and before
initialization, including on resumed and brownfield runs. Use `--phase all` when
a toolchain exists or will be introduced. On an initialized project repair in
place before the first dependent action. Exit 2 returns missing, conflicting and
unconfirmed declarations. Exit 1 is a read failure. Neither establishes readiness.
After resolving missing fields, if `unconfirmed` has entries, repeat the same
readiness command with `--request`. Show only changed choices, their sources
and any exact commands in one review. Ask the owner to send the returned
`confirm project` reply verbatim. Never submit that reply for them. It expires
after 15 minutes. Requesting a reply does not authorize anything. Re-read
readiness and require `confirmed: true` before initialization or dependent work.
The prompt hook checks the current record digests. A changed choice requires
fresh confirmation. A new clone needs its own confirmations. Commands still
need separate execution authority. If capture failed, refresh the review.

During intake and repair, add `--sync-questions` on discovery and again
after confirmation. This reconciles the inspected phase in open-questions.md.
Review the resulting diff before staging. Leave the flag off for read-only
checks. A conflicting human edit requires reconciliation. Never replace the file. Link a gap to its owner and
affected gate, resume without duplicates, and close it only on verified resolution.
Unknown background observations may remain. A required input cannot be dropped,
invented or classified as a low finding. Resolve all applicable keys before proceeding.

Inspect existing material first. Show the user a compact group of candidate values
and their sources. Ask only about missing, conflicting or changed decisions. Reuse
traceable, unchanged decisions. Record the actual choice and attribution. Reject
placeholder values. For a real absence, state the boundary and why it applies,
such as "Local-only project with no publication remote". Never ask for a credential.
Use the exact keys below as current record titles in the named owner. Use one record
per key, with a meaningful statement and `basis: user-reported` only for an actual
user decision. Retain observed evidence separately. Reconcile existing records
through the supported update operation instead of duplicating them.

| Owner | Setup decisions |
|---|---|
| project | outcome, failure-experience, integrations, risks, distribution |
| tech-stack | default-branch, remote, forge, tracker, merge-evidence |
| security-controls | allowed-licenses, bundled-licenses, registries, secret-store, prohibited-crypto, review-paths |

Ask about exclusions, supported users, data location, release intent, SPDX allow
and deny rules, transitive and bundled scope, package/container/tool registries,
secret store references, approved primitives, migration/CI/deploy scope and any
custom paths. Establish protected branches, forge, provider CLI, runner trust,
required jobs, merge method and durable tracker. A missing remote requires an
explicit choice. An unavailable remote does not mean local-only.

### First commit and existing checkout repair

For an unborn branch verify the symbolic HEAD and absence of its ref. Ask for
the intended default and feature names. With consent register the default
locally and use `git switch -c <feature>` before writing the baseline. Verify
the new symbolic HEAD. Keep the default unborn until approved integration. On an
existing checkout compare the confirmed default and protected branches with
`git config --local --get-all codearbiter.protectedBranch`. With consent add
each missing name using `git config --local --add codearbiter.protectedBranch <name>`.
Read back and verify. Never replace custom protections or assume a clone inherited them.

Offer the installed `git-enforce.py scan-staged` as a baseline secrets scan.
After approval record a tech-stack command titled `secrets-scan` with purpose
`secrets-scan`, cwd `.` and argv containing the resolved Python executable,
the absolute installed `${CLAUDE_PLUGIN_ROOT}/hooks/git-enforce.py` and `scan-staged`.
Use the actual paths for this host. Always run it on the final staged tree.
Keep stronger project requirements. A governance-only baseline needs no
invented test or lint commands. Commit reviewed proposals together through
commit-gate. Bind the batch acceptance review to that immutable commit and
record the accepted decisions together in a separate governed commit. Never
invent a parent or mark proposals accepted before review.

Before planning implementation, capture `runtime-version`, `packaging` (name,
layout and build), `platforms`, `test-framework`, `coverage-profile` (metrics,
threshold, scope, exclusions and hosts) in tech-stack and `conventions` in
coding-standards. Review test, coverage, audit and lint dependencies together.
Separate tool install, profile binding, command adoption and execution authority.
Register tech-stack command records titled `test`, `lint`, `secrets-scan`,
`coverage` and `audit`. Use matching command purposes except coverage and audit,
which use `other`. Include exact argv, cwd and run_state. Syntax-only compilation
cannot stand in for lint. Check every surface independently, preserving stronger
existing profiles. Recheck changed inputs. Inventory is a completeness check only.
Verify actual authority and semantics before using it. No repository record grants
permission to execute or claims a passing result.

For retained Markdown, use the same owners and a line of the form
`- key [user-reported]: value`; command values are JSON objects with purpose, argv,
cwd and run_state. Keep existing content. Never silently convert formats.

For a decomposition question put the question in `statement` and the user's actual
nonblank answer in `answer`. Set `type: question`, `status: answered` and
`basis: user-reported` alongside the normal identity, scope and references.
Do not put an answer on other record types.
