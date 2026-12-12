# State-contract program checkpoint

## December 12, 2026 · Runtime and evidence review

[PR #1098](https://github.com/arbiterForge/codeArbiter/pull/1098) remains a draft at `e1bb06db`. The CI and Docs runs on [#1165](https://github.com/arbiterForge/codeArbiter/pull/1165) passed for `b1c90ace`. The follow-up branch `codex/1098-runtime-evidence` includes that change. The observations below cover the implementation through `24d304d3`, before adding the two transition selections in this checkpoint.

The fixes separate remote credentials from local Git reads, align reviewer severity across hosts and coordinate generated files. Route retirement now checks the current decision and release history. Publication rechecks the release identity and actual package bytes. The qualification report checks the installed helper before and after resubmission.

All seven findings from the earlier checkpoint now have [implementation references](coverage-ledger.json). The [progress record](progress.json) adds two Pi transitions. Releasing a file hold cannot replay the original change. Losing the Windows launch response keeps the command on hold across restart. The ledger now lists **293 of 2,162** rows as implemented and awaiting qualification. No task gained qualification. The integrity check at `24d304d3` verified 105 frozen files and classified 850 existing observations as applicable and 1,019 as stale.

| [Offline Pi checks](evidence/qualification-24d304d3/pi-offline.json) | Passed | Skipped | Failed |
| --- | ---: | ---: | ---: |
| Windows x64 | 1,178 | 8 | 0 |
| Ubuntu x64 on WSL | 1,147 | 39 | 0 |

The selected refusal and interruption cases account for 57 distinct checks. Windows passed all 57. Linux passed 42 and skipped 15 Windows checks. The local runs excluded live and installed Pi. The locked host failed its dependency audit. On the original PR code, the Windows native shutdown diagnostic reached its five-second deadline without returning frames. Its cause and the four earlier unknown outcomes remain open.

Verify the child changes on the integration branch and reconcile the site updates from `main`. Resolve the host audit and repeat the diagnostic on a second Windows image. The earlier participant download is unavailable. Verify a fresh package, upgrade and rollback before asking the maintainer to test. Merging into `main` and publishing each require explicit approval.

## December 12, 2026 · Earlier privacy checkpoint

The integration branch is at `e1bb06db`. [PR #1098](https://github.com/arbiterForge/codeArbiter/pull/1098) stays in draft for participant testing and explicit approval. Publication requires separate authorization.

The authenticated verifier received HTTP 404 on the original job lookup. GitHub also returned 404 for runs `44347755000`, `44425846015`, `44437176108` and `44473399830`. Current Actions reads succeeded. These observations do not establish why the records are unavailable.

The [ledger](coverage-ledger.json) retains the 302 original references in the history of the 284 affected rows. Those rows now trace their implementation at the original commits. Restoring tested status requires fresh evidence for the relevant assertions from a trusted push. That checkpoint left seven findings planned, namely W-F02, W-F08, W-F09, SF13, SF14, C-F04 and C-F05. The implementation record, historical unknowns and release gates remain separate in [progress](progress.json).

The [public copies](public-copies.json) omit personal identifiers. Original proofs keep their original digests and use an explicit retention commit. Earlier checkpoints below describe their own revisions.

## November 17 hosted follow-up

The original Docs, Farm, Sandbox and Pi tool audits accepted only the approved picomatch advisory. The three plain tool production audits reported zero vulnerabilities. Windows Pi RPC and shutdown passed, as did Windows Hook isolation and Linux and macOS Hook checks. [Child CI](https://github.com/arbiterForge/codeArbiter/actions/runs/44215833586) · [Docs CI](https://github.com/arbiterForge/codeArbiter/actions/runs/44215833774)

Three separate failures have local repairs. The Docs coverage test now checks both execution paths followed by the rendered verification. Windows Recovery passed its original suites and observations, then the uploader refused parent-directory segments. The upload now resolves the original directory and requires the two exact files. Linux locked debug capture now runs before the three nested compatibility checkouts. All ten compatibility steps retain their commands and order. The clean-source guard still rejects nested checkout dirt.

The 120 affected source bindings were refreshed. All 1,739 source records verify locally. The successor requires fresh hosted CI and Docs before the child can merge. #1098 remains draft for user testing.

## November 17 scoped audit approval

The maintainer approved GHSA-fc5q-39xc-vjpf at high severity through November 24, 2026 for four exact lockfiles. The shared checker verified current npm reports for the Docs graph and all three plugin build and test toolchains. The three plain npm tool production audits passed independently. The approval expires automatically and a changed lockfile fails the gate. [GitHub advisory](https://github.com/advisories/GHSA-fc5q-39xc-vjpf)

The ledger refresh updates 393 affected source records. The original source reader verified all 1,739 records. Historical runtime results retain their original source and CI bindings. Fresh hosted checks are required before #1119 can merge.

## November 17 verification

The local code binds the remaining original route, command catalog, debug-resubmission and output-rollback evidence. Local checks passed 132 readiness tests and 21 Docs authority tests. A clean Windows checkout built the native helper after 525 passing Go tests and three skips. Recovery source preparation and its 40 runtime tests passed. The separate npm binding test passed all 20 cases across five local runs. The original hosted npm timeout remains open.

The source reader verified 1,739 of 1,739 source records. The final CI and Atlas review refreshed 140 existing records while retaining their prior evidence and disposition. Thirty-three findings still require qualified evidence. The task record has 72 implemented and unqualified tasks, nine in progress, and one waiting to start.

The hosted head of #1119 is `48bf82eb`. The original CI and Docs runs finished with 59 successful checks, 11 failures, two cancellations and 12 skips among the selected jobs. Windows Pi RPC and shutdown passed. Four jobs failed the same high severity picomatch advisory and GitHub lists no patched release. A scoped audit decision is pending. The local repairs require fresh hosted execution. [Child CI](https://github.com/arbiterForge/codeArbiter/actions/runs/44160520956) · [Docs CI](https://github.com/arbiterForge/codeArbiter/actions/runs/44160520838) · [Advisory](https://github.com/advisories/GHSA-fc5q-39xc-vjpf)

#1098 is a draft for user testing before a merge to main. Installed, upgrade, rollback and participant qualification remain open.

## November 17 continuation

The local successor includes both Python source uploader routes, the complete readiness fixtures, and a shared profile check that rejects mixing two profiles from the same job. The C-F04 release-order check requires the original Hooks and Generated surface evidence from the same CI attempt. The Workflow recovery reader can authenticate nine cases from its original runtime suite. The installed recovery complement is still in progress. All 123 local readiness tests passed.

The source reader authenticated 1,218 of 1,739 source records against the candidate. The ledger gained 16 finite source findings and refreshed 240 existing bindings with their prior proof history. There are 521 stale source records and 33 planned findings. The task list records 72 implemented and unqualified tasks, nine in progress, and one waiting to start.

The hosted head of #1119 is `4d1145ad`. The Docs build and three plugin toolchains failed the high severity picomatch audit. GitHub lists no patched release. The original Windows Pi 1.5.0 job collected all 57 RPC records, settled the agent, and closed stdin before the process timed out. The retained debugger captured no stack. The tested read-context provider now attaches the passive shutdown trace locally. The shutdown cause still needs evidence.

#1098 remains a draft for user testing before any merge to `main`. [Child CI](https://github.com/arbiterForge/codeArbiter/actions/runs/44152342841) · [Docs CI](https://github.com/arbiterForge/codeArbiter/actions/runs/44152342782) · [Advisory](https://github.com/advisories/GHSA-fc5q-39xc-vjpf)

## Earlier checkpoints

The current local successor binds a finite W-F03 original policy observation, selects the fast native registry guard on all nine actual inputs, retains bounded SDK diagnostic phases, and corrects initialization/Sandbox prose. Proper affected regressions and scoped independent reviews are retained. The Windows Pi shutdown cause remains unresolved; no runtime deadline was increased.

Eight remaining native transitions now have exact six-platform named test compositions at original D482.133 native component records and7 bookmark/directory records receive same-status successors with old history preserved, replacing expired/near-expiry artifacts without new execution.49 findings remain PLANNED; this is accounting, not49 missing features.65 changed source-only bindings have provisional clause reassessment and require successors at the actual new committed code/docs epoch.

The original D482 CI passed. Docs attempt1 failed a Generator timeout; one failed-only retry passed at attempt2. The retained successful browser/report is still attempt1, not a new browser run or final-main Pages qualification.1119 head304 had86 successful checks,2 failures and11 skips: Windows Pi EOF was primary and merge readiness consequential. The current successor requires original staged admission and fresh exact-head CI/Docs before authorized integration merge. #1098 remains held from main for participant testing; publication is unauthorized. [Current development observations](evidence/observer-wording-304/development.json).

## Previous retained checkpoint

The #1119 successor includes the already reviewed mode/reader and prune repairs, final source60 admission and an exact eight-name native-suite registry correction. The original reader tests passed; snapshot membership failed because the expected list still named seven tests. The existing static eight-suite guard reproduced that mismatch and now passes. The next committed head requires fresh CI and Docs before merge.

Original normal `d4822a56` CI44046125471 finished SUCCESS; Docs44046125414 failed the single five-second Generator timeout (91 successful checks,1 failure,10 skipped). Its scoped Linux Pi RPC/scripted-parent package observation passed with all273 installed files unchanged. This does not qualify other hosts, human consent/fullPI-D07 or the whole normal run. Source777 is committed and authenticated;57 disposition obligations remain. #1098 stays held from `main` and publication remains unauthorized. [Current observations](evidence/work-adopt-registry-e408/development.json).

## Previous retained checkpoint

The prune hook now refuses canonical prefix siblings such as `.claude-other` before `self_heal`. Commit `2e09c637` includes the shared owner, all host mirrors and seven new boundary cases; the actual focused run passed13 tests with no skips after three original sibling regressions failed. These are local Windows checks with explicit race/platform limits.

60 additional source mappings complete current-source coverage of the remaining hook/work machines and edges:777 source records authenticate privately, and57 PLANNED dispositions remain (49 findings,8 native transitions). All28 previously advanced rows and their evidence histories remain exact. Source conformance does not promote tasks, runtime, installed hosts or participant acceptance. [Current observations](evidence/remaining-source60-followup/development.json).

The original normal `d4822a56` Docs run failed one Generator checksum-drift rejection test on its five-second limit (1570 passed,1 failed), with no checksum mismatch assertion reported; cause remains unknown. The separate #1119 Docs run succeeded. Both original CI watches remain distinct and pending at this checkpoint. #1098 remains draft and held from `main` for participant testing; publication is unauthorized.

## Previous retained checkpoint

PR #1118 merged into `major/state-contracts` at `d4822a56` after its original exact-head CI and Docs passed: 88 checks passed, 11 skipped. Fresh premerge verification also checked every reported context and the required merge gate. #1098 remains draft and held from `main` for participant testing; publication is unauthorized.

The next child contains committed mode exit/entry audit pairs and regular-file work adoption acquisition, generated across all three hosts. Actual original regressions, focused checks and independent code reviews are retained at their exact epochs. Recovery retains its queue, dual-storage-denial, crash/concurrency and platform/ancestor limits. The public Farm warning now agrees with existing run-ID refusal. These repairs are implemented; they are not future implementation tasks.

205 additional source-only mappings bring the selected current-source total to 717. Remaining PLANNED accounting is 117: 49 findings, 12 hook machines and 56 transitions. All old advanced rows and task/runtime histories remain intact. This is source/evidence accounting, not 117 missing features or task/scenario/installed/human qualification. [Current observations](evidence/source205-current-followup/development.json).

The original trusted normal run for `d4822a56` has started. Its exact-package installed qualification remains pending; the older Ac82 Linux Pi run failed the input guard after ten bytecode additions despite actual RPC/parent-TUI execution. The detached no-bytecode repair does not prove the sole historical writer. A new child source epoch still requires its own applicable hosted and installed qualification.

## Previous retained checkpoint

PR #1117 merged into `major/state-contracts` at `ac826ed2` after exact-head CI and Docs passed: 92 checks passed, 8 skipped. Its true merge preserves source ancestry. The original normal integration Docs run passed; CI remains running with a confirmed Linux installed Pi failure. The failing phase is under original log/artifact inspection. Main #1098 stays held for participant testing.

This local follow-up fixes legacy statusline uninstall overwriting a later user choice and link-audit filesystem escape, including Windows separators. Named original regressions and independent reviews are retained; all 82 statusline module tests pass, and the reviewed link-audit candidate has 40 passing focused tests plus scoped type checking. No installed/global-host acceptance follows from owned fixtures. Farm run-ID recovery wording and the Codex persona manual hint are corrected through their maintained owners.

261 additional reviewed source dispositions bring the selected current-source total to 520 and PLANNED accounting to 322: 49 findings, 50 machines and 223 transitions. All previous advanced rows and task/runtime histories are preserved. WF33 proposals are withheld for an actual persona persistence-failure repair; no inapplicability substitution is used. Source accounting does not establish runtime, task, scenario, human or release acceptance. [Current observations](evidence/source261-owned-followup/development.json).

## Previous retained checkpoint

Local code commits EA9 and59d856cb repair owned shard cleanup, repeated immutable blob transport, Darwin optional observer arguments, authenticated payload projection and Windows closed failure diagnostics. The Windows shutdown cause remains UNKNOWN. All current code scopes have independent review and focused regression checks; source13 reinspection preserves all owning literal spans.

The local source ledger records170 additional source-only dispositions:160PRESERVED and10narrowNOT_APPLICABLE. PLANNED accounting is583 (49findings/116machines/418transitions). Source-only assessment does not qualify runtime, host, task, human or release acceptance. Thirteen current source-only bindings supersede old active proofs after the CI argument repair; historical packets remain unchanged. [Source and code observations](evidence/source170-followup/development.json).

PR1116 is merged into integration atA713 after92PASS8SKIP. Its separate trusted normal run failed: combined88PASS4FAIL10SKIP. Three primary failures were Windows shutdown, Darwin shell expansion and Linux bytes serialization after the installed RPC passed. Actual parent TUI did not execute. The two setup defects and diagnostic loss are repaired locally; original failures remain retained. Main1098 stays OPEN/DRAFT and held for participant testing; publication unauthorized.

The code-only candidate original owner PASSED105frozen/1407records/489applicable/918stale; the earlier combined source170 prospective candidate PASSED1577/659/918 and strict259source projections. Final source13 stage checks and exact-head hosted CI are separate from these observations. Task states remain72IMPLEMENTED_UNQUALIFIED/9IN_PROGRESS/Q03NOT_STARTED.

## Previous retained checkpoint

Local follow-up `codex/state-contracts-source-and-shard-cleanup` repairs the confirmed C06 partial-spawn cleanup gap. The named regression failed on the original owner, all4new controls and13focused checks passed, and the unchanged original four-Python-child retention case passed (four effects exactly once; validated observation bundle). Cleanup owns direct children only and reports unconfirmed settlement; it does not claim descendant containment. [Actual observations](evidence/c06-owned-direct-child-cleanup/development.json).

PR1116 remains at its immutable384269dc head while complete CI/Docs finish. Canonical ledger remains753PLANNED;114private source-only proposals would reduce that to639 but are not adopted by this code repair. Task/runtime statuses remain unchanged. Parent1098/main remains held for user testing.

## Previous retained checkpoint

Child #1116 follow-up:29 independently reviewed source-only Pi cells reduce PLANNED accounting from782 to753 (49findings/149machines/555transitions). S03 machine/edit persistence remains PLANNED and unproven; all24 prior Pi source dispositions remain intact. This promotes no task or runtime epoch.

At `f5dff55e`, both Linux unit failures now retain progress in required full-runtime hashing near the30second limit. The unit verification gets an explicit120second budget for two inventories; all original identity/assertion guards remain. Windows Pi coverage timed out in the original overfull-journal test; its4097-file setup moves to a60second fixture hook while the original scan body keeps5seconds. Inner original phase was not retained, so fixture setup is not claimed as a proven cause. Local21producer/pure and3wiring controls passed; journal19passed/1existing privilege skip.

All three Pi adapter jobs passed at f5. The original successful Windows diagnostics archive authenticates nine completed provider warmups and one same-PID11-thread native capture. This confirms current diagnostic execution only and does not resolve oldPID7040 causality. Whole exact-head CI remains blocked by the known failures. [Observations](evidence/pr1116-verification-budgets/development.json). Parent1098 remains held from main for user testing.

## Previous retained checkpoint

The diagnostic batch also adds a separately owned5s hash-only provider warmup before additional observed Windows RPC targets, retaining all original fresh failure/worker verification and target30s cap. Unknown helper containment blocks target spawn. Four new controls and Root's first-directory retention regression pass;15 final class controls pass locally. Actual protected-DLL/Pi execution and recovered stack remain unproven.

Child #1116 at `bbc6f39d` is terminal BLOCK:66 checks passed,6 failed,13 skipped; Docs passed, CI and merge readiness failed. Both Linux producer units exceeded the unchanged30s cap under Python3.14.10; the new correction retains bounded phase/count/byte diagnostics without claiming a performance fix. Windows Hook selected unsupported Git `ucrt64/bin`; two genuine UCRT regression failures now pass along with all9 focused discovery/real-shell methods.

The additional observed Windows Pi discovery case exceeded30s after JS exit entry, while original natural discovery passed. The same PID was running before native capture and signaled exit0 after it; provider hashing exhausted the5s debugger budget, so no stack for that PID exists. Another PID's frames are not substituted. The cause remains UNKNOWN. The reviewed Pi parent-TUI implementation is folded into this same child;37 inert checks pass, actual TUI execution remains pending. No task or runtime epoch is promoted. [Development observations](evidence/pr1116-unit-phase-ucrt-development/development.json). Parent1098/main/publication remain held.

## Previous retained checkpoint

The next child prepares a first scripted public-parent-TUI Pi fixture on top of corrected1116 head `bbc6f39d`. Its37 affected inert controls and four generators pass. Only trusted normal installed Linux Pi1.5 will execute it, reusing existing installation/authenticated packages after original RPC success. Actual TUI execution, human acceptance and full PI-D07 remain pending; task status stays IN_PROGRESS. See [Pi development observations](evidence/pi-parent-tui-development/development.json). #1116 hosted checks continue separately; #1098/main/publication remain held.

Child #1116 at `15c57b7` is terminal:86 checks passed,6 failed,8 skipped; Docs passed and required merge readiness failed. All six native builders and all three Program integrity jobs passed. The next correction places the unchanged runtime-dependent npm unit on all six pinned Python3.14 jobs, retains17 pure Hook controls, and repairs Bash path alias/internal-entrypoint discovery. Local52 wiring controls and9 Bash controls pass. Producer bodies, publication assertions and deadlines remain unchanged. Fresh whole exact-head CI/Docs are required before child merge. Parent #1098 remains draft/held from `main`; publication is unauthorized.

The original Windows/Node20 farm timeout remains UNKNOWN. One unchanged12-task local case passed in4.32seconds under Node24; its different runtime and rejected structured handoff do not diagnose or waive the hosted failure. Two earlier attempts failed in controller/import setup. Optional diagnostic dependency-copy cleanup was blocked by automatic approval review; no deletion ran. See [development observations](evidence/pr1116-owner-bash-development/development.json).

Five release-owner families now have35 row-specific source-only PRESERVED cells (5 machines and30 transitions), covering39 literal clauses while retaining all9 tested S44 edges. This claims source conformance only; no task status or runtime epoch advances. PLANNED accounting is782:49 findings,153 machines,580 transitions. The Pi parent-TUI harness remains a private unexecuted proposal with a scoped process-group cleanup correction underway.

## Previous retained checkpoint

Child #1116 at `ef63f8c3` completed with hosted Docs SUCCESS and CI FAILURE:62 passing checks,10 failed,13 skipped; required merge readiness failed. Local corrective checks now cover runtime inventory bounds/inert links, the exact Q02 Hook guard, and real Git for Windows Bash discovery. All18 affected npm controls, the original token-scope method and7 real-Bash/discovery controls pass. Original failures remain retained; fresh full hosted checks are required before merging the child. Parent #1098 stays draft/held from `main`; publication is unauthorized.

One actual published-package Windows/Python rollback/reinstall case passed with pending/claimed/compacted history and independent target edits preserved. HW26 reuses actual original80 isolation cases, three installed Pi1.5 caller profiles and benchmark observations with raw-telemetry limits explicit; one new Windows/Node24 hard-kill case also passed. These are scoped observations, not full task or authorship qualification. Ten source-only site machine projections cover66 clauses, preserving every edge/task/runtime epoch. PLANNED accounting is817:49 findings,158 machines,610 transitions. See [current development observations](evidence/pr1116-portability-development/development.json).

## Previous retained checkpoint

PR #1115 is merged at `0b0ae193` after exact `9d714e4c` CI and Docs succeeded (92 successful checks,8 expected skips). Parent #1098 remains draft and held from `main` for user testing; publication is unauthorized. Its fresh normal CI43960617519 is observed separately. Normal Docs43960617323 failed:465 common members match exactly, but the browser-served tree also contained `workflow-atlas/.gitignore`, excluded by the pinned upload action. Local fix `d2b8c58a` moves this authoring rule outside public assets; full4-command generation and Astro build pass, preserving the exact-byte reader.

The next child adds closed HW04/NT04 producer identities and a Q02 implementation-only report profile. Local12 affected npm-identity controls pass, with a real read-only93.7MB-file RED->streaming GREEN. Composed execution passed58/59; the old source-only fixture correctly refused its inherited new native task. That fixture now explicitly disables unrelated opt-in native tasks and all7 original fixture cases pass; production guards are unchanged. Q02 transport controls use synthetic36+18 counters, not actual54 owner executions. Six-platform new producer observations and original Q02 owner reports remain required.

Nine reviewed native source-only machine projections cover41 literal clauses with accepted changes and historical prose corrections explicit. Existing edge histories/task states/runtime epochs remain unchanged. Baseline PLANNED accounting is827 (49 findings,168 machines,610 transitions). An isolated15-source preview passed strict original owners before further consumer changes; final staged applicability remains pending. Original normalM native40 has a scoped producer-phase PASS on allsix components, not whole-normal readiness. See [development observations](evidence/acceptance-bindings-development-M0b0/development.json).

## Previous retained checkpoint

At `970518e7`, Docs advanced past captures and refused an outdated Atlas source-review pin for the repaired native bridge. The three affected route nodes were re-reviewed; only that source pin and summary change. The full declared four-command generator and158 existing Atlas tests pass locally. Source-only conformance for N05/N06/N08 also covers all11 current clauses and43 explicit inputs; the N06 note retains the accepted NT-05 repair rather than the historical N-F10 bug. All existing edge histories, runtime proofs and task statuses are unchanged. Baseline PLANNED accounting is now836 (49 findings,177 machines,610 transitions). [Atlas/source observations](evidence/pr1115-atlas-native-source-followup.json) preserve the original failures and limits. Final strict candidate authentication, fresh whole child CI/Docs and normal integration checks remain required. Original Windows Pi native-exit cause is still UNKNOWN despite a fresh970 job PASS; parent #1098/main/publication remain held.

The OS-identity repair was pushed as `89a2d43b`. A subsequent Linux ARM64 child failure identified two old authoring OS mocks. Those now select the bridge's interpreter OS field; the exact case has a local Linux-identity RED then GREEN with all240 existing assertion AST nodes unchanged. Original Windows Pi also timed out after a JS native-exit entry; its underlying cause remains UNKNOWN and no Pi fix is claimed.  Other checks exposed two missed consumers: the new package regression was absent from the exact test-name registry, and Docs rejected a stale scaffolder capture. The registry now includes that method; an existing CI contract gains an all-eight-suite source-membership check with a genuine RED then unchanged GREEN. The scaffolder capture was freshly run twice through its owning harness, producing identical bytes, and all four captures pass the owning freshness check. [Consumer follow-up](evidence/pr1115-os-identity-consumer-followup.json) retains the actual failures, local results and setup correction. Final affected checks and complete fresh child CI/Docs remain pending; no original review or failure is erased. Parent #1098/main/publication remain held.

PR #1115 at `0ebdc80f` is terminal: 81 checks passed, three failed and 11 skipped; Docs passed. WindowsARM native conformance reached an actual cold commit-proof subprocess admission refusal. The requested executable/argv and initiating mechanism remain UNKNOWN. The structured-qualification and merge gates failed downstream. This was not a child timeout; passing native coverage/builder leaves do not qualify the failed whole run. A separate inert regression confirmed a framework OS-discovery shell hazard in both native selection and request dispatch. The shared bridge now uses interpreter OS identity; architecture and launch guards remain. This does not identify the original hosted target. [Repair observations](evidence/pr1115-windows-os-identity-repair.json) retain the regression and its limits.

Root adopted eight tested subjects for the next cohort. Native40 adds only N04:01, N10:01 and N10:04, retaining all prior 37 recipes, native16, six original platform authorities and the strict source/tag parser. Six new Go parents and 23 children passed across two retained captures (29 unique outcomes, not one fresh 29 run). Three existing declarations moved verbatim to the supported-platform owner; those exact Windows methods and focused operations vet pass. The direct missing/skip consumer and original completion/legacy companions remain required.

A genuine missing-route regression then 13 pure authority/source methods and 235 subtests pass. These use inert archives, not actual new hosted qualification. The catalog-byte case uses a synthetic aggregate at the real save guard; the historical STALE and receipts are explicit synthetic fixtures. A separate N19 direct guard characterization passes five outcomes and adds no Native41 route. [Development observations](evidence/pr1115-native40-development.json) bind exact source, receipts and limitations.

The 839 baseline PLANNED accounting obligations, ledger statuses, task states and runtime proof epochs are unchanged. Final affected review/integrity/intents, complete fresh child CI/Docs and successful trusted normal qualification remain required. Parent #1098 stays draft and held from main for user testing; publication is unauthorized.

## Retained prior Native37 checkpoint

PR #1115 at `2137136d` finished with 64 successful checks, three failed downstream gates, five cancellations and 13 skips. Docs passed. All five primary cancellations had no acquired macOS ARM runner or executed step and retained explicit provider capacity annotations. The budget-reader repair, generated Pi bundle guard and all three Program integrity jobs passed. No executed product assertion failure was observed in this run. Whole CI remains failed; no child merge is permitted yet.

The next source cohort has 37 exact native composition recipes, preserving the original native16 and all six platforms. New journal controls observe resultless replay preserving later work, recovery's own failed acknowledgement followed by a safe retry, and verified/changed unused-stage cleanup. Eleven named outcomes pass locally. Real public decision/readiness operations pass 15 outcomes; scope-reconcile and prerequisite receipt/history operations pass 18. The latter first exposed an invalid test fixture: the writer already refuses a satisfied prerequisite without evidence. The corrected case tests that earlier exact refusal and unchanged files; the original failed run is retained. These are characterizations of existing behavior, not invented product bug fixes.

Pi cleanup has four passing focused controls, all 64 owning tests and TypeScript: actual exclusive-file collision, complete removal, observable cleanup refusal and refusal to reauthorize a closed broker. It verifies the bounded retry options passed to Node; it does not claim observed operating-system retries. User-facing guidance now states ADR0049's HTTPS and literal `127.0.0.1` exception.

A complete independent source assessment preserves N18, N19 and N25 across all nine frozen source clauses, including changed callees and versioned schema behavior. Its 33 explicit production/frozen inputs bind immutable `2137136d` bytes. The new machine dispositions are source-only PRESERVED; all nine existing edge statuses/history remain unchanged. No runtime, task, installed, host, user or model proof is renewed. Three accounting rows move from PLANNED to source PRESERVED, leaving 839 baseline PLANNED obligations (49 findings, 180 machines and 610 transitions). This is accounting, not 839 confirmed missing features.

Final staged integrity/security/intent checks, a complete fresh child CI/Docs result, successful normal integration, stable-source applicability and remaining runtime/client/installed/human/model acceptance are still required. Parent #1098 remains draft and held from main; publication is unauthorized. [Development observations](evidence/pr1115-native-readiness-receipt-development.json) retain original failures, actual local commands and their limits.

## Prior retained checkpoint

PR #1115 at `fe04c049` has failed required CI checks; Docs passed. The original run is being retained to completion. CI caught two omissions: the workflow validator still expected25 instead of the reviewed45-minute Windows/contracts allowance, and the shipped Pi parent bundle was stale. The exact budget contracts now have48 passing local tests; two owning builds produce four byte-identical outputs, with only the parent regenerated. Individual native, Sandbox and Windows Pi jobs pass, but cannot qualify the failed workflow. Fresh complete exact-head CI and Docs remain required. See `evidence/pr1115-fe04-consumer-bundle-repair.json`.

PR #1115 at `d218c5cc` completed with 80 successful checks, two failures, two cancellations and 11 skips. Docs passed; whole CI failed. Windows/contracts exhausted its25-minute outer allowance without a failed named test; macOSARM never acquired a hosted runner. The corrective cohort raises only that Windows job allowance to45minutes, preserving individual command/test limits. The earlier hosted Node22 exit mechanism remains UNKNOWN. No passing individual job qualifies a failed workflow.

A real journal regression found ancestor targets wrote stages and a journal before refusing. A minimal shared component-wise case-folded guard now rejects those targets before staging and protects journal validation. The unchanged six parent tests and 23 child cases passed, followed by all 203 Windows store outcomes (52 parents, no skips). Package statement coverage was 71.14%; the changed helper covered 12/12 statements. The separate fixture setup allowance is now 60 seconds; the original case and six diagnostic controls pass. Typed native capture now retains fixed setup phases, validated worker error/detach fields and current instructions. Twelve pure controls passed; actual local Node24 capture passed through existing inbox libraries with83 recognized stopped-instruction frames, verified detach and preserved running identity. This does not resolve hosted Node22 exit.

The user selected HTTPS outside bounded loopback. Accepted ADR0049 records forward supersession without rewriting ADR0018/19. Provider/model admission and direct broker authorization now refuse external HTTP; child-visible downgrade redirects fail closed before their headers/body, while HTTPS/relative responses remain usable. Six targeted tests, all65 owning tests and owning TypeScript passed locally. Credentials, TLS verification and broker lifetime controls remain intact. Hosted/installed transport qualification is pending.

Native29 leaves89 original advanced native records unmapped (six findings,15 machines,68 transitions). Four additional journal/schema clauses require complete original parent/child outcomes on all six platforms. Nine fixture controls passed. Source inspection then found four required methods in Linux-only files: their22 exact declarations now live in a supported-platform owner, with Linux-specific assertions left gated. A source-membership regression caught20 absent bindings before repair; both source controls and the four unchanged Windows behavior tests pass. Two new journal characterization parents/24 children also pass locally. Static presence and fixture success do not replace actual all-six execution. N02:05, N03:01/02 and machine aggregates remain held.

The existing Ubuntu Docker owner now checks real builder cache hits, manifest invalidation and concurrent cold misses with immutable-image/runtime readback; only its owning TypeScript check has run locally. Original hosted builder effects remain pending. See `evidence/pr1115-transport-portability-development.json` for scoped results and retained failures.

S75:08 has a strictly authenticated source-only N/A disposition for the obsolete direct-write/no-transaction/no-rollback tuple. The finite original software19 routing inventory now has18 ordinary routes plus that source-only N/A, zero unmapped; this is routing accounting, not19 verified runtime outcomes. Both older runtime proofs remain; I/O failure, partial projection and four introduced recovery obligations stay applicable. No runtime proof epoch or task verification state was renewed. All842 baseline PLANNED accounting obligations remain, overlapping the advanced inventory. Final staged integrity, complete successful child CI/Docs, separate normal integration, stable-source renewal and installed/human/model acceptance remain required. Parent1098 stays draft and held from main and publication.

## Earlier retained checkpoints

PR [#1114](https://github.com/arbiterForge/codeArbiter/pull/1114) merged into `major/state-contracts` at `27d38a2ddc0f6fbf77671a86cad04cd1a02e43dd`. Its exact child head `25b6747e` passed full CI and Docs: 92 successful checks, eight expected skips, zero failures. The true merge retains the program's original source ancestry. Parent #1098 remains draft and held from `main` for user testing; publication is unauthorized.

The separate original normal integration runs are CI43829498560 and Docs43829498531. Docs built and passed its browser checks, then refused report emission. Its original browser observation was not retained, so the precise predicate is UNKNOWN. The shared reporter now retains bounded source coordinates without exception contents; the workflow retains the original browser observation after a refusal. The qualification and deployment guards stay fail-closed. Windows refused-launch diagnostics now retain five fixed categories without executable, argument or environment contents; legacy diagnostic records stay readable and all launch predicates remain unchanged. WindowsAMD64 cold installed-host conformance also refused an outer subprocess during the Claude author-dispatch phase. That original failure is under source diagnosis; the actual disallowed executable identity was not retained. Neither failed run qualifies the program.

The next batch adds eleven finite native recipes, bringing the total to19, without changing the original native16 selection. Recipes require real named parent/child outcomes from every existing native platform and original source/archive/upload authority. Bounded offline development captures exercised ordinary progress, nonempty dependent history, repository-free admission, caller-report binding, journal before-images and unavailable scopes. Local authority controls pass18; all-six hosted execution remains pending.

Three Sandbox routes now combine existing refusal/guard assertions with actual owned Docker effects: credential-blind home persistence, hardened offline/nonroot execution, and an aborted copy with retained partial bytes. Two initial cases passed; the tmpfs-copy fixture failed. A separately authorized image-layer copy-only successor passed and preserved its complete bounded result. The initial cause remains UNKNOWN. No images were pulled/built, no real provider was invoked, and the copy-only fixture does not weaken the hardened production execution case. Three finite routing controls pass. The supported Pi SDK footer owner/provider/component also passed one bounded local capture with a virtual terminal and data-only session; portable original-owner CI wiring is implemented and awaiting its original hosted run. These are not installed/human/model acceptance claims.

The unchanged live coverage ledger still contains842 baseline PLANNED obligations:49 findings,183 machines and610 transitions. This is accounting work, not evidence of842 missing features. Nineteen advanced native recipes leave99 original advanced native runtime routes unreconciled; the three Sandbox routes and SDK footer route leave one original software route (S75). These subsets do not replace the whole baseline ledger. S75's exact obsolete historical guard proposal and two debug finding proof proposals remain private and unadmitted. No task, proof or source epoch is restamped.

[Retained local observations and limits](evidence/remaining-effects-development/index.json) distinguish original failures, corrected fixtures, genuine product/component executions and inert authority controls. Current-source integrity, full new-head hosted CI/Docs, stable-source proof renewal, remaining real UI/model/human/parent/lifecycle effects and the unresolved Pi HTTP decision remain open. Earlier observations remain in progress checkpoint history and their original evidence records.

The unchanged integrity owner measured the93-path staged source/data tree:105 frozen files and1318 advanced records passed integrity, with523 applicable/795 stale/zero unknown. Only reporting fields and the retained summary followed this measurement. Applicability is not behavioral qualification; no stale record is promoted. Final-head hosted validation remains required.

PR #1115 at639f9e50 has four actual CI blocker classes: missing Sandbox intent binding, omitted exact workflow roles, noncanonical native policy ordering, and one missing conformance registry name. The corrective source preserves every strict guard, all19nativecells and all prior test names. Actual partial hosted positives include whole PRDocs,88Pi package tests with realSDKfooter,414Sandbox tests with realowned effects, all6nativeplatforms/84.3356%statementcoverage, and supported-host Pi/repository coverageunions. These do not qualify the failed whole run or a later head. [Corrective observations](evidence/pr1115-corrective-development/index.json) retain original failures, localRED/GREEN/sourcechecks and their limits. No ledger/task/proofepoch renewal.

## PR #1115 shared checkout repair

At source `19845104`, all 100 hosted checks completed (90 success, 2 failure,
8 skipped). The Windows retained-observation test failed; merge readiness failed
as its consequence. Docs and all six native and six cold-package jobs passed.
A separate owned-checkout regression confirmed a shared Git stat-cache false-clean
class; the exact original hosted index state remains unknown. The shared observer
now uses separate owned indexes for current-policy worktree and staged/conflict
checks, binds real HEAD/index stability, and refuses split indexes before shared
metadata can be touched. The named regression failed against the old helper;
13 final controls and 34 affected compatibility tests passed. Fresh full hosted
CI and Docs remain required before child merge. No qualification ledger or task
status is renewed. See `evidence/pr1115-checkout-repair/index.json`.

## PR #1115 composed CLI and Sandbox follow-through

The unchanged `a980c220` retry passed Windows RPC but whole CI remained failed:
90 checks passed, two coverage checks failed, and eight skipped. A real Git
cleanup fixture exceeded Vitest's five-second default under Windows coverage.
Its 14 original cases now use a bounded integration budget; the owning V8 run
and TypeScript check passed. Product cleanup assertions and retry policy remain.

The prepared N37 CLI route raises the composite native recipe count to 20,
retaining all original recipes and native16. Composed authority checks exposed
one old exact-set expectation; its correction and both CLI controls passed.
Sandbox documentation and shipped help now describe host build staging and the
agent's workflow role. Real shipped shell entries returned 0 and 7 while the same
owned container and volume survived; cleanup verified both absent. The actual
unsupported backend source unit passed on unchanged js/wasm under cached Linux
Node after three preserved failed setup/runtime/oracle attempts. These are local
development observations with explicit limits. S75 proof bytes are retained for
future admission; the ledger and its historical proof/status records stay intact.
See `evidence/pr1115-completion-development/index.json`. Fresh entire CI and Docs
and a subsequent successful trusted integration run remain required. PR #1098
is held from main and publication; the Pi HTTP policy choice remains pending.
