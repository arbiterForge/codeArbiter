# Site overhaul: one visual language, teaching motion, a connected machine

## Approval and authority

- Requested by the product owner in the work-session conversation on 2026-11-26 (America/Chicago;
  2026-11-27 UTC), after the 3D machine shipped: "Work over the rest of the site, holding nothing
  back, bring the same energy you put into the machine into everything, make my site wowing and
  educational".
- Decisions the owner chose in the same session, from offered options:
  - **Design latitude: "Bolder identity".** Revisit the landing structure and visual style (bigger
    animated hero, richer colour and cards), revising the October contracts wherever they hold the
    wow back.
  - **Merge authority: "Merge when green".** The implementer merges each PR once CI is green and an
    independent reviewer pass finds nothing blocking. The owner reviews on the live site and can
    revert any PR.
- This approval supersedes `DOCS-OVERHAUL.md` M3 (five-section landing) and M5 (quieter visual
  style) where this file says so. M1 (reader layer), M2 (one front door), M4 (lighter furniture)
  and M6 (split pages) stand.
- It does not authorize: Academy curriculum changes (`academy-source/` is separately owned),
  runtime, hook or gate behavior changes, releases or tags, invented evidence, ADRs (they are
  user-attributed), changes to search-pinned titles and descriptions, analytics, remote fonts or any
  new runtime network request.

## Thesis

The site is accurate and carefully governed, but it explains with prose where a picture would teach
faster, and its pages do not connect to the one model that ties them together. The overhaul gives
the site one visual language (the machine's symbols), motion that explains sequence, and explorers
over the long reference pages. The proof rules do not loosen: every fact shown in motion is bound
to its source by a test, exactly as the machine's model is.

## What stays fixed

- Proof before promise. Captured output is labelled captured; illustrative steps are labelled
  illustrative. No fabricated activity.
- A static reading path for every moving or interactive piece: complete without JavaScript, in
  print and for assistive technology.
- Keyboard operation, visible focus, `prefers-reduced-motion` (no movement, every step visible) and
  forced colours.
- Local-first delivery: no remote fonts, analytics or runtime requests. Motion is SVG, CSS and a
  small amount of script, with no new runtime dependency.
- Gold still means gates, decisions and primary actions. The richer palette adds the machine's
  meanings beside it rather than spending gold as decoration.

## Program

One pull request per theme, each independently reviewable and revertible.

| Slice | Theme | Outcome for the reader |
|---|---|---|
| S1 | Identity and front door | A landing that shows the machine working: an animated, source-bound trace of one command through the machine, the real captured replay, a render of the 3D machine, and richer cards that carry the machine's symbols. |
| S2 | Docs shell and machine joins | Every page says where it sits in the machine; every command and hook gate links to its part, with "Run this lane in 3D". |
| S3 | Reference explorers | A filterable hook-gate explorer, a command matrix with host spellings and a navigable changelog. Fixes the generator prose that escapes the voice gate. |
| S4 | Concept explainers | Each core concept opens with its idea as a step-through scene built on the S1 engine. |
| S5 | Glossary previews | Terms on concept and guide pages show their definition on hover or focus, from the one glossary. |
| S6 | Learning path map | The four stages as a visual route. Progress is not stored: the docs keep no completion state, and Arbiter Academy is where progress is checked. |
| S7 | Polish | Consistent heading case, readable simple tables on phones, a final cross-site pass. |
| S8 | Records | The provenance page leads with HTML knowledge, the default for new projects, and a machine tour follows a change from the edit to the record you update. In the machine, a read passes the hook bus where the read hook adds its note. |

## S1 done-criteria

- `scripts/scenes/` holds a typed scene model, a validator and a pure SVG renderer. A scene is a
  set of machine parts (nodes), handoffs (edges), terminal notes and ordered steps, drawn in a wide
  and a tall composition from the same data.
- The hero scene's nodes are machine parts. Their frames come from the machine key's kind frames,
  their zone labels from the machine layout, and every terminal string from the captured hook proof
  (`src/assets/proof/hook-proof.json`). Tests fail if any of them drifts.
- `SceneStage.astro` renders both compositions and an ordered step list. Without JavaScript the
  list is the complete reading path. With JavaScript the hero plays on its own only when motion is
  allowed and it is on screen, with a visible pause control; any control use hands the reader the
  steps.
- The landing tells one story in seven sections: hero with the animated trace; the real replay;
  the machine; outcomes; lanes with their real routes; hosts with every spelling; the closing call
  to action with fit. One primary action stays above the fold, and the search-pinned title,
  description and H1 are unchanged.
- `DESIGN-SYSTEM.md` records the bolder identity, the scene contract and the new landing structure.
  The landing tests assert the new contract rather than deleting the old checks.

## S2 done-criteria

- Joins come from the machine model, never a hand-kept list (`scripts/generator/machine-joins.ts`).
  A generated command page shows its lane's real route and links the lane part. A skill or agent
  page gains "In the machine" only where the model cites its own plugin file. Each hook gate names
  the parts whose hooks list carries it and the failure scenarios tagged with it.
- Hand-authored pages show "In the machine" chips in the orientation strip from
  `src/data/machine-map.json`; a test checks every page and part exists.
- Every link into `/concepts/machine/` resolves to an id there, checked against the build.
- Hook messages print character for character. Smart dash conversion is off site-wide, because it
  printed `--no-verify`, `--ff-only` and `--dry-run` as dashes; a build scan guards it.
- Inner pages carry the blueprint grid and a title that cools toward signal blue; gold stays on
  gates and decisions.

## S3 done-criteria

- The Hook Gates page opens with a decoder that turns a pasted hook line into its gate and the
  call site that printed it, a map of the two paths a gate fires on, and gate tiles that
  filter by effect and by where they fire. Each gate's one-sentence summary is checked against its
  call sites' kind; enforcers and what a gate acts on come from the S2 joins.
- `/reference/commands/`, previously a dead address, is the Command Matrix: every command spelled
  for every host from the shipped catalogs, with level, workflow, lane route and what replaces each
  alias. A command no host ships fails the build.
- The changelog opens with its whole history as one bar per release, a filter by kind and word
  over every entry, and a jump to any release; release links are checked against the built page.
- The generator's own prose is free of separator dashes (done in S2 and kept by its test).

## S3 follow-up

- S3 (#1149) was merged before its independent review finished, which broke the merge rule above.
  The review then found eight blocking problems on the live pages:
  - four gate summaries claimed more than their hooks do (H-01, H-09b, H-12, and H-02 with H-20);
  - the map implied every tool call passes all four hook points in order;
  - the decoder could freeze the tab, and it named one gate or call site where two print the same
    text;
  - the chosen filter lost its label in forced colours.
- The follow-up fixes all eight. It also fixes the non-blocking findings it could verify: desktop
  overflow in the matrix, changelog jumps and print while filtering, the extractor's escapes and
  dropped values, a sidebar entry for the matrix, and "family" in place of "workflow".
- Merge rule, restated: a slice merges only after its independent review has reported and every
  blocking finding is fixed.
- Routed to the owner and not fixed here: a hook-level finding from the same review. Changing
  hook behavior is outside this program.

## S4 done-criteria

- Ten concept pages open with their idea as a step-through scene: the concepts index (why a
  probabilistic engine needs gates), gated lanes (a feature), test-first (a fix, red before
  green), auditability (trimming the audit log), ADRs (decisions belong to you), SMARTS (autonomy
  with a record), provenance (memory is the repository), JIT context (forgetting the rules in a
  long session), persona and context (the review fleet) and checkpoints (the checkpoint lane).
- Each scene is the machine model's own scenario or lane route, laid out by
  `scripts/scenes/route-scene.ts`; every tour and failure scenario with steps builds a valid scene
  (a test), so any of them can open a page later without new prose.
- Each scene shares a part with its page's machine map and links to the same scenario in 3D.
- Consecutive steps at the same part share one node, so a scene never shows a part twice in a
  row.
- Every step names the part it happens at, in words, so the step list (the accessible content
  and the reading path without JavaScript or in print) says what the drawing shows.
- The JIT page plays `tour-read-pointer`: the read hook, its four kinds of record, the pointer
  budget, what silence means and why advice is not permission, from `pre-read.py` and
  `_readinjectlib.py`. Its hook step plays no read animation: the 3D machine routes a read
  straight down the read arm with no stop at the hook bus, so the animation would show the read
  skipping the hook the step describes. A hook-bus stop for reads is a later machine change. The provenance page still shows why memory lives in the repository
  (`tour-memory`), and one sentence above that scene says how it ties to the page. A drift
  scenario can be built from existing parts (record, working tree, status lane, receipts), but it
  waits for the records audit: the page follows the Markdown record format, while new projects
  default to HTML knowledge, whose staleness check and commit behavior differ.
- The scenes reuse the model's words, so the model was audited against the plugin source (3.8.9)
  first. The audit of its tours, failure scenarios, glossary and labs found 41 statements that said
  more than the source or something else. All are corrected here. The scenario where a sprint
  approves its own plan is retired: a sprint request is the authority, so there is no second
  approval to skip.
- Carried from the S3 follow-up's last review: a line that two gates share is labelled with both,
  and the decoder announces a one-line summary instead of its whole result.
- The independent review of S4 found three more statements that said more than the source: what
  H-18 refuses, what the guards refuse on the audit logs, and what a sprint logs. They now say
  exactly what the guards check and what SPRINT.md records.

## S5 done-criteria

- A glossary term in prose carries its glossary definition: a mouse hover or keyboard focus shows
  it beside the term, and a screen reader hears it as the link's description. Touch, print and
  no-JavaScript readers follow the link to the glossary entry, which is the complete path.
- Two kinds of term link get the definition: an author's own link to a glossary entry, on any
  page; and on a teaching page (concepts, guides, getting started, overview, enforcement, FAQ,
  product tour), the first mention of a term in prose, built by
  `scripts/glossary/rehype-glossary-terms.ts`.
- `scripts/glossary/glossary-terms.ts` decides, entry by entry, which spellings name a term. A
  word that pages also use in other senses links only in a phrase that carries the glossary's
  meaning, or only where an author links it. A glossary entry without a decision fails the build.
- Headings, links, code, tables, buttons, summaries and evidence boxes never gain a term link,
  and the page that explains a term in full does not link it.
- The card follows WCAG 1.4.13: the pointer can move onto it, Escape closes it without moving
  focus, and it stays while either trigger holds it, the pointer on the term or the card, or
  keyboard focus on the term.
- The previews put the glossary in front of every teaching page, so its entries were checked
  against the plugin source (3.8.9) first. Eleven are corrected (advisory, the arbiter flag,
  CONFIRM-NN, decision log, gate, hook, lane, marker, orchestrator, override and tribunal), and the
  page now says how each host spells a command. For example, a gate is a phase exit condition and
  the hooks' numbered gates are its mechanical kind, while a reminder refuses nothing; hooks run on
  Claude Code, Codex and Pi, and codeArbiter's pre-commit and pre-push backstop runs in git;
  lanes fall into the six families of
  `command-routes.json`; and a tribunal convenes thirteen lenses. No entry calls a log permanent
  or a guard complete.

## S6 done-criteria

- `/learn/` opens with the Learning Path as a route: the four stages in order, each with its
  target, module count and time, who should start there, and the proof that ends it in a line,
  which the stage below states in full, then the capstone. Each station links to its stage below.
- The route is drawn as a lane in the machine's symbols: a stage is a stop in the lane's chevron
  frame, and a proof is the diamond, the frame of a decision that is yours, in gold, the only gold
  on the route. A signal-blue bar under each stage shows its time against the longest stage,
  solid to its least time and fainter to its most where its pages give a range. The route's and
  the stages' labels, such as the route's title, the stage targets and the capstone's label, are
  blue, not gold.
- The map and the stages render from one file, `src/data/learning-path.ts`, and each module's
  time is the one its own page states in `journey.time`, a range where the page gives one. A
  lookup (a reference page, a section of a page read earlier, or a symptom-driven page) has no
  time. Tests check that every module link resolves to its page and to the section it names:
  in CI against the sources (the machine page's sections come from its layout data, and the link
  audit checks the generated reference pages), and locally against the build as well; that each
  module's time matches its page; that the times, to the half hour,
  are the page's stated total, which leaves the untimed lookups and the capstone out; that the map
  follows the page's stage headings; and that the capstone's task count matches its list and its
  closing sentence.
- The scroll-driven drawing uses longhand animation properties: a minifier folds an `animation`
  shorthand and `animation-timeline` into one shorthand that browsers reject. A browser test checks
  the built stylesheet animates when motion is allowed.
- The plan's first wording kept progress in the reader's browser. The page's own contract says the
  docs site does not store completion state, and a test holds both this page and the Academy
  overview to it, so S6 stores nothing. Tracked practice stays in Arbiter Academy.
- Stage 3 now says what the sprint procedure does: the request authorizes the agreed work with no
  second approval of the spec and plan, SMARTS is for genuinely hard trade-offs, the sprint log
  holds material decisions, and an open pull request is the default end.
- The map is plain links and needs no script. It reads in order on a phone, in print, in forced
  colours and to a screen reader; where the browser ties motion to scrolling and motion is
  allowed, the lane draws itself as it comes into view.

## S7 done-criteria

- Section headings are in sentence case and page titles in title case, as `VOICE.md` now says. A
  test holds every heading to it, with the product and tool names that keep their capitals; an
  anchor never changes, because anchors are lowercase.
- None of 23 pages, one or more of each kind, scrolls sideways at 320, 360, 768, 1024 or 1440 px with
  real scrollbars, and a browser test names the widest offender if one does. The machine page's
  header now wraps.
- Every simple table on a docs page fits its column without sideways scrolling: it stacks into
  labelled rows at and below its own width, which the build estimates from the text its cells
  cannot break, and every simple table stacks at 30rem and below. In a body cell's inline code, a
  token of 14 or more characters wraps after a separator without changing its copied text, and a
  stacked row reads as label beside value on a wider column. A browser test checks every page with a table at four widths.
- Gold marks decisions, gates and actions; labels are signal blue and list markers steel, as
  `DESIGN-SYSTEM.md` now lists. A browser test checks each kind of label on a page that has it,
  and every element on every page whose class contains `kicker` or `eyebrow`, for signal blue
  itself; a label under another class name is checked only where that kind is listed.
- A diagram or table that scrolls sideways takes keyboard focus while it scrolls, and axe checks
  every hand-written page and a sample of generated pages against WCAG 2.2 A and AA, on a phone,
  and one page of each kind on a desktop.
- Pages describe each guard by what it checks: the hook table and the override guide no longer
  call a log permanent or a guard complete, and the override guide's renamed audit-trail section
  keeps its earlier anchor. The enforcement page and the hook scripts say exactly when the persona
  and the read hook's notes are injected, including Pi's trust prerequisite.

## S8 done-criteria

- The provenance page takes HTML knowledge first and the Markdown format second in each section:
  what a record or entry records, what `knowledge.py stale` and the startup drift line report,
  each disposition, the commit path and the manual route. Each statement follows
  `core/pysrc/knowledge.py`, `includes/knowledge.md`, the context-check and commit-gate skills and
  `session-start.py`, and the page says that nothing runs `stale` for you.
- The page plays its own scenario, the drift tour, so it needs no lead to bridge a neighbouring
  tour. The machine viewer lists the tour with the others.
- The glossary's provenance entry and the status lane's drift text describe both formats.
- In the machine a read passes the hook bus, where the read hook adds a note naming what governs
  the file, or nothing, and never blocks; the read-pointer tour plays its read there with the
  security pointer. The read arm's text names the hook's four tiers, and its machine line says
  what a read passes on its way to the files.

## Verification per slice

Site typecheck, the full `npm test` (build, vitest, Academy base, rendered release applicability),
the link audit, `.github/scripts/check_site_voice.py`, the production-browser suite including axe,
and inspected desktop and phone captures of every changed surface. Then an independent review
pass, green CI on the exact head, merge, the Pages deploy, and a read-back of the live page.
Browser automation is not screen-reader or real-user certification.

## Rollback

Each slice reverts as one unit: its data, renderer, components, styles and tests. Public URLs are
kept, so a revert never breaks an inbound link.
