# codeArbiter architecture and command routes

The chart uses Claude Code command names. Codex and Pi expose the same shared
workflows through their host adapters. A request in plain language follows the
same owner, prerequisites and approval rules as the corresponding command.

> Update this chart when a command, skill, agent or route changes. Edit the
> [shared routing table](../core/surface/includes/routing-table.md) at its source
> and regenerate the host copies. See invariant 4 in
> [Lazy-load bundles](./patterns/lazy-load-bundles.md).

## Three governance hosts, one kernel

The repository has four sibling plugins, but only three are governance hosts.
`ca-sandbox` is infrastructure. Claude Code, Codex CLI, and Pi are generated
from `core/pysrc/` and `core/surface/`; host descriptors select names, paths,
capabilities, and tool classes without copying governance policy.

| Host | Adapter entry | Public command form | Runtime boundary |
|---|---|---|---|
| Claude Code (`ca`) | `hooks/hooks.json` | `/ca:<name>` | native hook events and Claude agents |
| Codex CLI (`ca-codex`) | `.codex-plugin/plugin.json` + generated hooks | `$ca-<name>` | compatible hook events; published releases from 0.7.5 include packaged resource charters (not native agent registrations) for host-provided threads, with exact static-package and route-closure release gates |
| Pi (`ca-pi`) | `extensions/codearbiter.js` | `/ca-<name>` with `/skill:ca-<name>` fallback | TypeScript lifecycle/tool wrappers call the bounded Python bridge; roles use hardened child Pi processes |

Pi's parent extension stays dormant until the repository is enabled and Pi
reports affirmative project trust. It registers aliases, dispatch, farm preview,
and native compaction only after the shared enforcement lifecycle is ready. The
enforcement-only child extension cannot register public aliases or recurse.
The complete `ca-pi` adapter is a Feature Forge `preview`: it is available for
real use, but broader testing is still required before stable status or a claim
of 100% validation.

## How to read the chart

Solid arrows show the main route. Dotted arrows show conditional paths.
The orchestrator selects the owner of the requested work. The owner loads
only the skills and agents it needs.

An explicit review batch sends findings through `finding-triage` and
`verdict-aggregator`. The read-only verdict is `PASS`, `BLOCKING_FINDINGS` or
`INCOMPLETE`. Missing required results take precedence, and the verdict
retains every blocking finding. CRITICAL and HIGH findings block the affected
change, including findings from the architecture reviewer. Only a checkpoint
sends the verdict to `checkpoint-aggregator` to write a dated report. The
report itself grants no approval. Authors and scouts return their work
directly to the coordinator.

A diagnosis records the evidence and the next decision. A confirmed code
defect needs a regression test that fails on the original behavior. The
`/ca:fix` owner can request a bounded diagnosis and resume work under the
existing repair authority. A design question goes to its decision owner.
A separate request to track work goes through `/ca:task`. An unresolved
diagnosis or a finding that needs no action leaves the board unchanged.

## What loads at startup

For Claude Code and Codex, `session-start.py` can clear a session mode marker
and repair an existing host-owned global statusline setting before it checks
`arbiter: enabled` in the project context. An enabled project can also
install Git hooks and start bounded fetch and update work. To inspect an
unfamiliar directory before opening an active session, use the
[passive check](../core/surface/commands/init.md#procedure) from a trusted
installation. Pi also requires affirmative project trust.

On an enabled prompt, the host supplies `includes/safety-core.md` and the
current mode body (`arbiter.md`, `includes/dangerous-mode.md` or
`includes/ops-mode.md`). Delivery is deduplicated by session, mode and
compaction generation. A mode change takes effect on the next prompt.
Routing tables, reference material, skills, agent instructions and the
`anti-slop-design` bundle load on demand.

## The chart

```mermaid
flowchart TD
    Start([Claude Code or Codex session opens]) --> SS["SessionStart maintenance"]
    SS --> ACTIVE{"Project enabled?"}
    ACTIVE -->|"no"| DORMANT([No project startup or persona])
    ACTIVE -->|"yes"| STARTSTATE["Set up the project and emit startup state"]

    STARTSTATE --> INITCHK{"Project context initialized?"}
    INITCHK -->|"stub with source"| C_createctx
    INITCHK -->|"stub without source"| C_decompose
    INITCHK -->|"yes"| READY["Present state and continue authorized work<br/>or await a request"]

    READY -. "arbiter mode" .-> BRIEF{{"First session of the day?<br/>(standup marker + any_actionable)"}}
    BRIEF -->|"first session (no marker)"| FULLBRIEF["Full read-only hygiene briefing + drop marker"]
    BRIEF -->|"later session, actionable"| OFFER["One concise offer line: run /ca:standup"]
    BRIEF -->|"later session, nothing to do"| BRIEFNONE([emit nothing additive])
    FULLBRIEF -.->|"user opts in"| C_standup
    OFFER -.->|"user opts in"| C_standup

    READY --> TURN{"Prompt submitted"}
    TURN -->|"mode"| REPORTMODE([Report current and available modes])
    TURN -->|"mode --arbiter / --dangerous / --ops"| FLIP["Apply the mode change or report failure"]
    FLIP --> NEXT([Await the next prompt])
    TURN -->|"work request"| INJECT["Supply the current persona if needed"]
    INJECT --> OWNER["Route the request to its owner and apply its gates"]
    OWNER --> IMPL
    OWNER --> SHIP
    OWNER --> DEC
    OWNER --> META

    subgraph IMPL["Implementation"]
        C_feature["/ca:feature"]
        C_sprint["/ca:sprint (--farm opt)"]
        C_fix["/ca:fix"]
        C_refactor["/ca:refactor"]
        C_debug["/ca:debug"]
        C_chore["/ca:chore"]
        C_task["/ca:task"]
        C_spike["/ca:spike"]
    end
    subgraph SHIP["Commit &amp; Ship"]
        C_commit["/ca:commit"]
        C_pr["/ca:pr"]
        C_watch["/ca:watch"]
        C_cleanup["/ca:cleanup"]
        C_review["/ca:review"]
        C_checkpoint["/ca:checkpoint"]
        C_tribunal["/ca:tribunal"]
        C_release["/ca:release"]
        C_adddep["/ca:add-dep"]
    end
    subgraph DEC["Decisions"]
        C_adr["/ca:adr"]
        C_adrstatus["/ca:adr-status"]
        C_reconcile["/ca:reconcile"]
        C_conflict["/ca:conflict"]
        C_threat["/ca:threat-model"]
    end
    subgraph META["Project &amp; Meta"]
        C_decompose["/ca:decompose"]
        C_createctx["/ca:create-context"]
        C_init["/ca:init"]
        C_status["/ca:status"]
        C_ctxcheck["/ca:context-check"]
        C_statusline["/ca:statusline"]
        C_doctor["/ca:doctor"]
        C_standup["/ca:standup"]
        C_override["/ca:override"]
        C_audit["/ca:audit"]
        C_prune["/ca:prune"]
    end
    subgraph SKILLS["Skills (bodies load only on route)"]
        S_brainstorm["brainstorming"]
        S_writeplans["writing-plans"]
        S_execplans["executing-plans"]
        S_sdd["subagent-driven-development"]
        S_tdd["tdd"]
        S_refactor["refactor"]
        S_debug["debug"]
        S_commitgate["commit-gate"]
        S_finishing["finishing-a-development-branch"]
        S_dispatch["dispatching-parallel-agents"]
        S_release["release"]
        S_crypto["crypto-compliance"]
        S_secret["secret-handling"]
        S_secarch["security-architecture"]
        S_declife["decision-lifecycle"]
        S_decvar["decision-variance"]
        S_decompose["decompose"]
        S_ctxcreate["context-creation"]
        S_ctxcheck["context-check"]
        S_cleanup["post-merge-cleanup"]
        S_worktrees["using-git-worktrees"]
        S_tribunal["tribunal"]
    end

    FLEET["REVIEWER FLEET (read-only, by path matrix)<br/>security · auth-crypto · dependency<br/>migration · coverage-auditor"]
    TRIAGE["finding-triage"]
    VERDICT["verdict-aggregator<br/>Return one read-only verdict"]
    AUTHORS["AUTHOR agents (one fresh per task)<br/>backend · frontend · infra-author"]
    A_authcrypto["auth-crypto-reviewer"]
    A_dep["dependency-reviewer"]
    A_challenger["decision-challenger (optional)"]
    A_internal["scout · grader (INTERNAL)"]
    A_designq["design-quality-reviewer<br/>(via frontend-author on UI)"]

    C_feature -->|"full lane"| S_brainstorm
    S_brainstorm -->|"spec approved"| S_writeplans
    S_writeplans --> S_execplans
    S_execplans -->|"per batch"| S_sdd
    C_feature -. "small lane (logged)" .-> S_tdd
    S_sdd --> S_tdd
    S_tdd -->|"after Phase 1"| AUTHORS
    S_tdd --> COV["coverage-auditor (Phase 4)"]
    S_sdd -->|"Phase 4 quality"| FLEET
    S_execplans --> S_commitgate
    S_sdd -. "opt-in isolation" .-> S_worktrees
    AUTHORS -. "UI change" .-> A_designq

    C_sprint --> SPRINTMD["SPRINT.md (mode body)"]
    SPRINTMD --> S_brainstorm
    SPRINTMD --> S_writeplans
    SPRINTMD --> S_sdd
    SPRINTMD -. "--farm" .-> FARM["farm.md worker dispatch"]
    SPRINTMD --> S_commitgate

    C_fix --> S_tdd
    C_refactor --> S_refactor
    S_refactor -. "new test seam" .-> S_tdd
    S_refactor -. "diff is a feat" .-> C_feature
    C_debug --> S_debug
    S_debug -->|"confirmed code defect + actual repair authority"| C_fix
    S_debug -->|"confirmed non-code cause"| NONCODE([return to operational owner])
    S_debug -->|"design question"| DESIGNQ([surface decision to attributed owner])
    S_debug -->|"no action, positive closure evidence"| NOACTION([close without state write])
    S_debug -->|"unresolved"| UNRESOLVED([report discriminator and resume condition])
    C_chore -->|"deps lane"| A_dep
    C_chore --> S_commitgate
    C_task --> WORKOWNER{"Selected work owner"}
    WORKOWNER -->|"native"| WORKPY["work.py"]
    WORKOWNER -->|"legacy board"| TASKPY["taskwrite.py"]
    C_spike --> SPIKEBR["spike/* branch (commit-gate EXEMPT)"]
    SPIKEBR -->|"findings note"| SPIKENOTE([spikes/&lt;slug&gt;.md])
    SPIKEBR -. "promote" .-> C_feature

    C_commit --> S_commitgate
    S_commitgate -->|"applicable gates pass"| COMMITDONE([commit created])
    C_pr --> S_finishing
    C_pr -. "--watch" .-> C_watch
    C_pr -. "--cleanup" .-> S_cleanup
    C_cleanup --> S_cleanup
    S_cleanup --> CLEANPROOF["Prove the merge and confirm affected artifacts"]
    S_finishing --> FLEET
    S_finishing -->|"PR only"| PRDONE([PR opened])
    S_execplans -. "via commit-gate, /feature terminal" .-> S_finishing
    SPRINTMD -. "via commit-gate, /sprint terminal" .-> S_finishing
    C_watch --> WATCHPROC{"Check results for the current PR head"}
    WATCHPROC -->|"red"| DIAGNOSE["Diagnose and propose a fix<br/>Use a spike branch only at the configured depth"]
    DIAGNOSE -. "authorized repair" .-> C_fix
    WATCHPROC -->|"green"| MERGEGATE([Notify and offer a merge])
    WATCHPROC -->|"interrupted"| INCONCLUSIVE([Report observed checks and stop])
    C_review --> S_dispatch
    C_checkpoint --> S_dispatch
    S_dispatch --> FLEET
    C_checkpoint --> A_drift["architecture-drift-reviewer"]
    A_drift --> TRIAGE
    FLEET --> TRIAGE
    TRIAGE --> VERDICT
    VERDICT --> REVIEWOUT([Return verdict to caller])
    C_checkpoint -. "after receiving the verdict" .-> SAVE["checkpoint-aggregator"]
    SAVE --> SAVED([Write the dated report and update the override count])
    C_tribunal --> S_tribunal
    S_tribunal -->|"after cost acknowledgment (STOP gate)"| TRIBROSTER["tribunal-lens-reviewer × active lenses<br/>(read-only, waved dispatch, resumable from<br/>.codearbiter/reports/&lt;run-id&gt;/)"]
    S_tribunal -. "large repo" .-> A_mappers["map-structure · map-deps (optional)"]
    TRIBROSTER --> TRIBREPORT([report.md — never a gate])
    TRIBREPORT -. "explicit authorization only" .-> TRIBISSUES([findings filed as GitHub issues])
    C_release --> S_release
    S_release --> S_commitgate
    S_release -->|"on authorization"| TAGDONE([tag + GitHub Release])
    C_adddep --> A_dep
    A_dep -->|"BLOCK on license/supply-chain"| DEPVERDICT([dependency verdict])

    S_tdd -. "scope-touch: crypto/TLS/hashing" .-> S_crypto
    S_tdd -. "scope-touch: secret r/w" .-> S_secret
    S_crypto --> A_authcrypto
    S_secret --> A_authcrypto
    AUTHORS -. "auth/crypto/secret change" .-> A_authcrypto

    C_adr --> S_declife
    C_adrstatus --> S_declife
    S_declife -. "optional red-team" .-> A_challenger
    C_reconcile --> S_decvar
    S_decvar --> A_internal
    S_decvar -. "optional" .-> A_challenger
    C_conflict --> CONFLICTSTOP["Pause affected work and possible dependents<br/>Show both sources and the dependency scope"]
    CONFLICTSTOP --> USERRESOLVE([User resolves the conflict])
    CONFLICTSTOP -. "independent and authorized" .-> CONTINUE([Continue unaffected work])
    C_threat --> S_secarch
    S_secarch -. "MAY dispatch" .-> FLEET
    S_secarch -->|"STOP only on critical threat"| THREATOUT([threat report])

    C_init -. "--check --passive --root" .-> PASSIVE([Inspect activation before startup])
    C_init --> INITSCAFFOLD["scaffold .codearbiter/"]
    INITSCAFFOLD -->|"source exists"| C_createctx
    INITSCAFFOLD -->|"greenfield"| C_decompose
    C_createctx --> S_ctxcreate
    S_ctxcreate --> A_internal
    C_decompose --> S_decompose
    C_standup --> STANDUPGIT{{"Report hygiene and confirm selected actions"}}
    C_prune --> PRUNEPY["prune-transcript.py (dry-run default)"]
    C_doctor --> DOCTORPY["doctor.py (live-fire probe, read-only)"]
    C_statusline --> WIREPY["wire-statusline.py"]
    C_status --> STATUSRO([read-only state summary])
    C_status -. "drift" .-> S_ctxcheck
    C_ctxcheck --> S_ctxcheck
    S_ctxcheck --> DRIFTREPORT([Read-only drift report])
    S_ctxcheck -. "explicit refresh request" .-> REFRESH([Refresh selected context])
    C_audit --> AUDITRO([read-only governance packet])
    C_override --> OVERLOG["Require the applicable approvals and record the override before proceeding"]
```
