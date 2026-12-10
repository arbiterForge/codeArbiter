# Documentation design system

This is the contract for codeArbiter's public documentation. It exists so the landing page,
hand-authored guidance, and generated reference feel like one product without turning every page
into a custom layout.

## Product principles

1. **Proof before promise.** A claim about enforcement is paired with a mechanism, transcript,
   dated verification record, or source link.
2. **One page, one reader outcome.** A reader should know why the page matters, how to act on it,
   what success looks like, and where to go next.
3. **Source-visible reference.** Generated pages add reader orientation but retain the exact shipped
   source in a collapsed block. Curated prose never replaces the implementation contract.
4. **Local-first delivery.** Fonts and production assets ship with the static build. The site makes
   no runtime request to a font or analytics service.
5. **Bold, legible confidence.** The site shows the machine working rather than describing it.
   Gold identifies decisions, gates, and primary actions; it is not a general highlight color.
   Gold marks a gate, a decision or a verdict, the capstone, a primary button, and what a reader
   acts on: links, disclosure controls and the current page in navigation, which take the site
   accent. A label informs, so it is signal blue: kickers and eyebrows, a page's level and time,
   roles, kinds, column headers and ordinal numbers. A list marker is structure, so it is steel.
   The landing page keeps its gold brand accents. The machine's other meanings carry the rest, as
   the machine's key states them (signal blue is model and agent activity, red refuses, green
   passes, ivory is a record, steel is structure, a dashed outline is outside the machine). Motion
   explains sequence and is removed under `prefers-reduced-motion`. `SITE-OVERHAUL.md` records the
   owner's 2026-11-26 choice of this bolder identity over the October overhaul's quieter style.
   `test/browser/gold-labels.spec.ts` checks each kind of label on a page that has it, and every
   element on every page whose class contains `kicker` or `eyebrow`, for signal blue itself: a
   component's own paragraph rule can grey a label as easily as gild it. A label under another
   class name is checked only where its kind is listed in the test.

## SMARTS decisions

### Landing shell

| Option | Scalable | Maintainable | Available | Reliable | Testable | Securable |
|---|---|---|---|---|---|---|
| Keep the home page inside the documentation sidebar | Adequate | Strong | Strong | Strong | Strong | Strong |
| Use a full-width Starlight splash and keep the docs shell for inner pages | Strong | Strong | Strong | Strong | Strong | Strong |
| Build a separate marketing application | Strong | Weak | Adequate | Weak | Weak | Adequate |

**Decision:** use Starlight's splash shell. It creates a first-class product entrance while keeping
one build, one navigation system, and one link/search index.

### Typography

| Option | Scalable | Maintainable | Available | Reliable | Testable | Securable |
|---|---|---|---|---|---|---|
| System fonts only | Adequate | Strong | Strong | Strong | Strong | Strong |
| Vendor reviewed variable-font subsets with their licenses | Strong | Strong | Strong | Strong | Strong | Strong |
| Runtime Google Fonts request | Adequate | Adequate | Weak | Weak | Adequate | Weak |

**Decision:** bundle the Latin subsets of Manrope Variable and JetBrains Mono Variable as static
assets, with their complete OFL-1.1 license texts beside them. They add no package or production
network dependency and give product and technical surfaces distinct voices.

### Reference orientation

| Option | Scalable | Maintainable | Available | Reliable | Testable | Securable |
|---|---|---|---|---|---|---|
| Hand-edit generated pages | Weak | Weak | Strong | Weak | Weak | Adequate |
| Keep source embeds only | Adequate | Strong | Strong | Strong | Strong | Strong |
| Add collection-specific orientation in the generator and keep source embeds | Strong | Strong | Strong | Strong | Strong | Strong |

**Decision:** commands state how to invoke them in Claude Code and Codex; skills state that the
orchestrator routes to them; agents state that an owning skill dispatches them. The generator owns
that distinction across the full collection.

## Tokens and primitives

Shared tokens and primitives live in `src/styles/design-system.css`.

- **Typography:** `--ca-font-sans`, `--ca-font-mono`, and the `--ca-text-*` scale.
- **Spacing:** `--ca-space-1` through `--ca-space-9`.
- **Surfaces:** `--ca-bg`, `--ca-bg-raised`, `--ca-bg-panel`, `--ca-line`.
- **Meaning:** `--ca-brand` for gates/actions, `--ca-positive` for verified state,
  `--ca-danger` for blocks, `--ca-preview` for Feature Forge status, and the machine's
  `--ca-info` (model and agent activity), `--ca-record` (records) and `--ca-steel` (structure).
- **Motion and depth:** `--ca-ease-out`, `--ca-dur-*`, the `--ca-glow-*` shadows and the
  `--ca-blueprint` grid. A glow, and a scene's live handoff, follows the meaning of what it lights.
- **Components:** `.ca-button`, `.ca-panel`, `.ca-pill`, `.ca-eyebrow`, and
  `.ca-reference-lead`.

Page-specific selectors belong in `src/styles/landing.css` or a named component. Do not add
one-off colors, font stacks, or spacing values to content files.

## Reading layer, evidence layer and surfaces

The plan and its acceptance tests are in `DOCS-OVERHAUL.md` and
`test/content/docs-overhaul.test.ts`.

- **Cards where the reader chooses or watches.** A card (`.ca-panel`, `.ca-lane-card`, `.ca-host`)
  marks a choice: an entry point, a host, or a guide or concept directory. Since S1 a card may also
  frame something to watch: a landing outcome with its drawing in the machine's frames, or a scene.
  Guarantees inside body pages and ordered sequences stay plain lists or prose; a panel is still
  not emphasis.
- **Evidence one click down.** Body text says what the product does. Qualifications, receipts,
  version-scoped verification records and scope boundaries go in `LimitsAndEvidence` (MDX) or
  `<details class="ca-evidence">` (Markdown): a native disclosure that prints expanded and draws
  with system colors under forced colors. `VOICE.md` ("Where caveats belong") owns the wording rule.
- **Landing structure (S1).** Seven sections in this order: the splash (promise, one primary action
  and the animated machine trace); the captured hook replay (`#proof`); the machine (a real render
  of the 3D viewer, its zones and source-computed counts); outcomes as a three-item list, each with
  a drawing in the machine's frames; lane cards, each carrying its lane's real route; host cards
  with a spelling picker; the final call to action with the fit lists. Only the splash has an
  eyebrow, or any label styled like one. Digests, tags and publication commits stay inside the replay's disclosure. The artifact
  workbench, trust row and curriculum live on the product tour, the first-feature guide and the
  Academy.
- **Orientation strip.** `PageContext` renders one line (level, time, outcome). A guide or concept
  page that Academy lessons practice adds a second line, `.ca-page-context__practice`, linking those
  lessons (`src/data/topic-map.json`). Prerequisites and the completion check open from
  `.ca-page-context__more`.
- **At a glance.** A command or skill reference page puts its reader fields (use it when, don't
  use it for, what it asks you, what it produces; internal-only skills: runs inside, what it
  produces) under one `## At a glance` heading as a `<dl class="ca-reader-fields">`, in a fixed
  order, directly above the body. It is not a card: label and value sit in two columns, and stack
  at 50rem and below. The generator renders the values' inline markdown to escaped HTML
  (`render-reader-fields.ts`), because a raw HTML block is not parsed as markdown.
- **Narrow screens.** At 50rem and below the splash docs rail becomes a compact tab on the tray's
  moving edge and the landing takes the full width. The drawer's keyboard and focus contract is
  unchanged.
- **One theme.** The site is dark-only (`ThemeProvider.astro`, `ThemeSelect.astro`). Section
  dividers fade at both ends; gold stays on gates, decisions and primary actions.

## Page completeness contract

### Getting Started

Answer: what must be installed, what command to run, what the reader should observe, how to verify
enforcement, and where host behavior differs.

### Guides

State the outcome and prerequisites, give an ordered procedure, show observable success, cover the
likely block or recovery path, and link the exact command reference.

### Concepts

Explain the problem, the mental model, one concrete example, how the concept changes real use, its
limits, and the next practical page. A definition alone is incomplete.

### Generated reference

- **Command:** invocation, purpose, example, gates, alternatives, exact source.
- **Skill:** routing context, phases or behavior, exits, gates, related commands, exact source.
- **Agent:** dispatch context, tool/model boundary, output or findings contract, related routes,
  exact source.
- **Hook gate:** tag, condition, effect, exact emitted message, source location.

### Trust and lifecycle

Compatibility, enforcement, privacy/network behavior, uninstall, troubleshooting, changelog, and
license must be findable without reading the landing page top to bottom.

## Required verification

Before documentation changes ship:

1. Generate the reference and build the static site.
2. Run unit tests, typecheck, and the post-build link audit.
3. Crawl every sitemap route for HTTP success, one H1, a description, and image alt text.
4. Inspect the landing, one page from each hand-authored category, and one page from each generated
   collection at desktop and mobile widths.
5. Test keyboard focus, search, reduced motion, and horizontal overflow.

## Human-operable guides and product demonstrations

A guide is complete when a reader can identify the inputs, permission and repository state needed
to begin; the actor and surface for each important action; the resulting artifacts; the facts to
review; observable completion; safe recovery; and the next useful step. This is an editorial and
reader-task contract, not a requirement to repeat eight headings in every reference entry.

Keep project-level greenfield planning distinct from typed feature/sprint pairs, preserved legacy
Markdown pairs and inline small-lane work. Use the owning implementation for exact names and
boundaries. Compatibility aliases remain addressable; primary navigation follows reader journeys.

The product tour uses one scenario and explicitly distinguishes native-generated draft artifacts,
actual local fixture test results, illustrative conversations, and installed-host evidence. No tour
control grants authority or mutates project state. Real artifacts are immutable capture outputs;
curated projections never replace native validation or make a digest an authentication claim.

Demonstrations must have a static reading path, keyboard-operable controls, no compulsory autoplay,
no remote font or analytics requests, reduced-motion and forced-colors support, and constrained
horizontal scrolling for code. Reuse the site's tokens while preserving product-specific exceptions,
including the statusline's violet default. The six header destinations and sidebar order share
`site/scripts/journey-navigation.ts`; generated reference classification still owns reference groups.

Before merging changes to demonstrations, run the fixture integrity tests, actual Python example
checks, the existing site checks and the production-browser tests. Inspect desktop and narrow
screens. Browser accessibility automation is not screen-reader or real-user certification. The
human acceptance task is to perform the guide without the author supplying an omitted step.


## Peer cards and reader-first workflow maps

Opt a component's peer list or grid into `data-ca-layout="peers"` when its `gap`
owns sibling spacing. The shared rule removes direct-child block margins only.
Do not apply Markdown's adjacent-sibling spacing as well: it offsets later cards
and reduces their stretched border-box height while the first fills the row.
Keep equal column widths and aligned card boundaries within a row. In a single
column, different amounts of content may produce different heights. Do not hide
content, truncate warnings, or impose fixed heights merely to make cards equal.
Intentional split layouts and prose spacing are not peer-card defects.

Workflow guides introduce what readers receive, what they must inspect or decide,
and what evidence permits continuation before exposing implementation routing.
Use `ReaderJourney` for a static, ordered four-step map; label its lane and host
boundary. It is an explanatory sequence, never live status, an execution trace,
or evidence that any step has completed. Keep the detailed implementation diagram
in a native disclosure and retain the full operating procedure below it.

Verify peer geometry from computed browser styles at desktop, tablet and narrow
widths, including expanded Academy lists and every selectable exhibit state.
Check reading order, keyboard disclosure, no-script access, forced colors, print,
and non-root links. Inspect actual captures, not only a green overflow test.


## Task-oriented guide discovery

The guide directory reads titles, descriptions, outcomes, levels and estimates from the same
content collection that renders each guide. `scripts/guide-directory.ts` owns only task grouping
and reading order. Add each new guide there; missing, duplicate and unclassified routes fail the
build rather than silently disappearing. Retain section anchors when reorganizing the landing page.

Filtering is a progressive enhancement over the complete static directory. It makes no request
and persists no query or selection. Hidden results must leave keyboard navigation as well as the
visual layout; clearing restores the full list and input focus. Printing restores all guides, even
when the screen is filtered. Keep main site search distinct from this metadata-only finder.

Reuse peer spacing, tokens and content-sized cards. Verify combined filters, empty results,
client-navigation reattachment, no JavaScript, keyboard, print and non-root paths against rendered
output. Card labels and estimates are guidance, not release or compatibility claims.


## Readable tables

Simple Markdown/MDX tables on docs pages are enhanced at build time by `rehype-table-shell.ts`.
Their presentation lives in `src/styles/readable-tables.css`, registered with the site styles.
A table is simple when it has one header row with a name for every column, and no spans, nested
tables or authored header associations. Only the corner may be blank: in a two-way table the
first column names each row, so its cells stand alone without a repeated label.

Each simple table stacks below its own width, the width at which its columns stop fitting. The
build estimates it from the text a cell cannot break and gives a column of sentences room for a
few words a line. Every simple table stacks at 30rem and below, so a phone in portrait reads rows. The
estimate reaches the stylesheet as `--ca-stack-below`, in rem, and the shell's font size turns
the container query's 40em into that width. So a table of short names keeps its columns on a
laptop, and a table of long identifiers stacks before it would scroll. In a body cell's inline
code, a token of 14 or more characters, such as an identifier, path or URL, may wrap after a
separator (`_`, `/`, `|`, `=` or `-`) through `<wbr>`, which adds no character: copied text and
search are unchanged. Prose wraps as it always does.

A stacked row puts each label above its value on a phone, and beside it from 30rem, where the
row reads as a definition list. The original cell nodes exist once. Column headers retain native
associations and explicit table roles; the repeated labels are hidden from assistive technology
and search indexing. Column headers and the repeated labels are signal blue, because they label
and gold does not. No JavaScript or saved preference is needed.

Keep the scroll presentation for complex headers, spans, nested tables and authored header
associations; do not flatten those relationships by guessing at labels. Academy pages keep it
too, because they render from the Academy's own source. Code/path values in stacked rows wrap
without changing their copied text. Do not shrink fonts, clip values or omit a host to make them
fit.

Page-level overflow checks cannot establish cell readability. Test each rendered text range against
its cell and viewport, compare desktop/mobile content, and inspect all table rows. Verify retained
semantics, no-script reading, text enlargement, forced colors, print and base-prefixed links.
Screenshots are reading evidence, not full screen-reader or cross-browser certification.


## Concepts and execution-order maps

`CONCEPTS-OVERHAUL.md` owns the approved program and its remaining slices. Concepts explain
why a mechanism exists, its place in actual work, the record it owns, a concrete example and
common misinterpretations. Page length is not evidence that a reader can use the model.

The feature execution map is an editorial projection under `scripts/execution-maps/`, not a
runtime router, new tool or approval protocol. The model pins its reviewed source and gives
nodes and handoffs explicit owners. Source-excerpt checks catch drift in those anchors; they
are not automated proof of complete runtime equivalence. Re-review changed behavior before
updating the pin or its excerpts. Do not make the image match new source by weakening a test.

Commands, skills and agents are role rows, not sequential categories. Draw execution across
those rows in order. Preserve caller returns, task repetition, applicable reviewers, human
acknowledgements and the actual final outcome. In particular, the finishing skill reuses the
PR procedure in place; drawing a fresh `/pr` invocation would misrepresent the contract.

`ExecutionMap.astro` uses the same data for chapter diagrams and an equivalent ordered HTML
reading path. Chapter selection does not run product actions, persist state or grant authority.
All chapters remain readable without JavaScript and in print. On narrow content columns,
use full-sized reading steps instead of shrinking the desktop graphic until it is illegible.
Optional review roles are visibly conditional, and detailed returns remain inspectable.

The Concepts navigator and sidebar share grouping and order. Curated reference text links to
explanations; generated pages remain generator-owned. Existing diagram addresses remain stable.
Check actual rendered text bounds, all selections, source links, desktop label sizes, keyboard,
no-script reading, text enlargement, forced colors and exact-candidate screenshots. Do not
confuse a passing diagram check with installed-host, runtime, release or human approval evidence.


## Concepts decision and evidence exhibits

C02 uses a shared, source-bound teaching record rather than a second authority model. SMARTS
comparisons label hypothetical constraints, keep both options visible for each lens and preserve
verdict/strength distinctions. Decision handoffs compare caller authority, not a universal lane.
The periodic checkpoint map retains its command/skill/agent result sequence and its real report
endpoint; it is not the typed acceptance checkpoint.

Evidence-view controls only change reading visibility. Use separate fields for supported claim,
unproved claim and next inspection, never an Approve/Verify button on illustrative data. Reconnect
controls after client navigation; make no request or persistent write. Without JavaScript and in
print, retain all cases. Pair foreground/background tokens for forced colors and test every state,
not only the first card. Preserve full-text content and labels under enlarged text and narrow
widths. Existing guide-table and peer-spacing rules still apply.


## Recorded context observations

`ContextExplorer` presents a checked capture, not an emulator or live governance console.
The capture producer runs real read/provenance helpers and Git content hashing only in a
disposable repository. Retain exact inputs, source identity and hashes, the emitted text,
observed deduplication and hash-call scope. A helper observation is not host activation,
end-to-end execution, authority or verification of the reader's project.

The prose, optional static diagrams and actual observations must distinguish all matching
candidates from the bounded result. Never display first-match routing when the owning helper
composes tiers. Distinguish the estimated pointer budget from a model tokenizer or complete
workflow cost. Do not convert silent, stale, absent or unverifiable results into an all-clear.

All observations are statically readable; selection hides only reading sections and must not
persist state, change the URL or run a tool. Print restores every case. Serve the machine-readable
capture from the same JSON import rather than maintaining an independent copy. Historical
research and hardening notes retain attribution without asserting current efficacy.

Test each state, actual text bounds, enlarged text, normal/forced colors, keyboard focus,
no-script and print paths, navigation/back and base-prefixed links. Inspect real rendered
captures after the final build. Keep arrowheads in explicit user-space units with their tips
centred on the path endpoint; their shafts must approach straight without crossing the head.


## Workflow-specific execution maps

The six C04 route definitions in `scripts/execution-maps/workflows.ts` own their
ordered role nodes, handoffs, conditional paths, important results and actual endpoint.
`WorkflowMap` supplies the same model to the existing `ExecutionMap` component;
`renderExecutionSvg` uses it for retained public diagram URLs. A guide's four-step
reader orientation is not replaced by the implementation map. Keep the map behind
a native disclosure, with a full ordered reading path for narrow screens and no JavaScript.

Chapter numbering is cumulative, not a hard-coded four-step offset. An empty role
row can be meaningful: dependency review does not acquire an invented intervening
skill just to fill the picture. Greenfield and brownfield are independent routes,
not phases joined by a connector. Command labels also identify owning procedures;
they do not tell the user to repeatedly invoke the same command at each node.

The source record must identify simplifications, current-source versus installed
capability, approval boundaries, review returns, publication prerequisites and
real alternate exits. No diagram endpoint may imply release or PR creation where
the owning route ends in context, a decision record or a dependency change.
Keep known source contradictions separate from presentation repairs.

Before publishing map changes, validate canonical excerpts, source identities,
endpoints, continuous numbering, unchanged public URLs, all map selections and
base-prefixed links. Inspect actual desktop/mobile captures, arrow endpoints,
text bounds, expanded disclosures, no-script reading, doubled text, forced colors,
print and useful full-text search results. Source excerpts and successful rendering
are not proof of an installed workflow or a universal accessibility certification.

### Execution-map reading addresses

Procedure URLs and exact map URLs serve different reader tasks. Keep both in the
workflow metadata; the route directory labels them separately. A chapter's explicit
native permalink reveals its enclosing disclosures and selects that chapter. Add
previous/next reading links at the end so a reader need not scroll back to the chooser.
These links do not signal executed work or approval. Ordinary chooser buttons do not
write history, storage or network requests; explicit links use native URL fragments.

Resolve fragments as bounded literal element IDs within the owning map. Ignore
invalid encoding and unrelated targets. Preserve all content without JavaScript,
restore the complete path in print, and disconnect page-specific listeners during
client navigation. Test direct load, reload, repeated navigation, Back, nested
initialization alternatives, same-fragment links and keyboard focus against built HTML.


## Scenes and the machine's symbols

`SITE-OVERHAUL.md` owns the program; S1 adds the engine. A scene (`scripts/scenes/`) is machine
parts, handoffs, terminal notes and ordered steps. `validateScene` rejects a scene whose elements
are not each revealed exactly once, whose steps focus or travel what is not yet shown, whose node
or note boxes or handoff vertices leave the frame of either composition, or whose labels or
terminal text overflow their boxes. `renderSceneSvg` draws a wide
composition for desktop columns and a tall one for phones from the same model, so a narrow screen
gets a re-laid diagram, never a shrunken one. Terminal notes appear only in the wide drawing;
each step carries its full terminal text, which the phone layout shows in the step text.

- **Symbols.** A node is a machine part. Its frame comes from the machine key's kind frames and its
  zone label from the machine layout; tests fail when either drifts. Use the same frames for any
  site drawing of a part (`framePath` in `machine-render.ts`).
- **Evidence.** Every step is labelled. A step is `captured` only when its terminal text is real
  output and equals the capture; anything else, including the input a capture sent, is
  `illustrative`. The site's own words about captured output (an exit code, say) are an
  `annotation`, drawn as plain text outside the terminal box. The evidence line accounts for every
  step by number, computed from those labels.
- **Reading path.** `SceneStage.astro` renders both drawings aria-hidden and an ordered step list
  that is the accessible content. Each step names the part it happens at, in the part's own frame
  and colour, so the list says what the drawing shows. A reader who moves to a step hears its
  number, title, part and caption. Without JavaScript, in print and under reduced motion every part
  is drawn and every step listed. With the player one step shows at a time; the others stay in the
  reading order and hold nothing focusable, and the track is sized to the tallest step so it
  never jumps.
- **Autoplay.** Only the landing hero plays on its own: while a third of it is on screen, the tab
  is visible and motion is allowed, always with a visible pause control. Any control hands the
  reader the steps for the rest of the visit. Other scenes wait for Play or a step. Pausing, or
  the scene leaving the screen, takes the token off, settles the current step and ends every
  running animation at its final frame, so nothing moves after the reader has stopped it.
- **Lifecycle.** Players are created on `astro:page-load` and destroyed on `astro:before-swap`:
  timers, animation frames, observers and listeners. No storage, history or network use.
- **Scroll-linked drawings.** Small decorative drawings (the landing outcomes) may assemble as they
  scroll into view, through CSS scroll-driven animation only where the browser supports it and
  motion is allowed. Their default is the finished drawing. A card that holds one clips with
  `overflow: clip`: `hidden` makes it a scroll container, and the drawing would track the card
  instead of the page and never assemble.

- **Machine joins.** A page that explains a part of the machine says which part, and links it.
  Generated reference pages join through `scripts/generator/machine-joins.ts`, from the model's
  cited sources, lanes, hooks lists and scenario tags; hand-authored pages through
  `src/data/machine-map.json` and the orientation strip's "In the machine" chips. Pages the model
  does not cite (uncited agents, aliases, lenses, most Academy lessons) get no line rather than a
  guessed one. A hook gate names the parts that enforce it (they cite a file that prints it) apart
  from what it acts on (other parts whose hooks list names it). A lane's route renders with the
  shared `.ca-route` line on the landing and on its command page. Chip colours follow the part's
  zone; an outside part keeps steel with a dashed outline, the machine's frame for outside.
- **Verbatim technical text.** Text a reader may copy (flags, hook messages) never passes through
  smart typography: dash conversion is off, and hook messages render as escaped HTML.
- **Concept scenes (S4).** A concept page opens with `ConceptScene.astro`: one of the 3D machine's
  own guided tours or failure scenarios, or a lane's route, drawn as a scene by
  `scripts/scenes/route-scene.ts`. The words are the machine model's, so the scene adds no claim
  of its own, and every step is illustrative. A concept scene never plays on its own. It links to
  the same scenario in the 3D machine, and `test/content/concept-scenes.test.ts` requires it to
  share a part with the page's machine map. The concepts index is the one page without a map,
  because it introduces the whole machine; the test names that exception. Where the model has no
  scenario of a page's own mechanism, the scene shows the problem the mechanism answers, and a
  `lead` sentence above it says how the two connect. Only the provenance page does this, and the
  test pins it. The hint "Press Play, or choose any step" shows only once
  the player has shown its controls. A route that returns to a part draws it again, so the route
  still reads in order; only steps in a row at one part share a node.
- **Compact scenes.** A route scene lays three stops a row (about 830 units wide), so its wide
  drawing stays legible in a prose column down to a 38rem container; the hero (1280 units) needs
  60rem. Below that, both use the tall drawing. A failing-first step (`fail`) is red like a
  refusal: the token, the live handoff and the ring.

Verify each scene's steps in a real browser: autoplay and pause, keyboard stepping, reduced
motion, no JavaScript, the phone composition, forced colors and axe, plus inspected captures.

## Reference explorers

`SITE-OVERHAUL.md` S3 adds three tools over the long reference pages. Each renders through
`PageTools.astro`, between the page title and the generated Markdown, keyed by route id, because
generated pages cannot hold components. Styles live in `src/styles/explorers.css`.

- **Hook Gates** (`GateExplorer.astro`, `/reference/hooks-gates/`). A decoder matches a pasted
  `BLOCKED` or `REMINDER` line, or any part of a message, to its gate and the exact call site
  (`src/scripts/gate-decoder.ts`); a placeholder matches any text, quotes and dash spellings are
  normalized, and white space is ignored so a terminal wrap can fall mid-word. Matching is plain
  substring search, never a pattern built from a message, so no paste can make it backtrack. When
  two gates or two call sites print the same text word for word, the decoder names all of them
  and says the printed gate ID decides. A map shows the two paths a gate fires on, each two steps
  in order: a shell command (the shell gate, then the git backstop inside a commit or push) and a
  file write or edit (the file gates, then the reminders), with each script and the tools
  `hooks.json` registers it for. A reminder's ID is dashed as well as blue. Gate tiles filter by
  what a gate does and where it fires. Data comes from `scripts/explorers/gate-index.ts`: call
  sites, `hooks.json` events, the machine joins, and one sentence per gate from
  `src/data/gate-summaries.json`. A test binds each sentence to its gate's kind and to the facts a
  reader acts on (H-01's branch names, H-12's skipped statuses, H-09b's override), and refuses a
  sentence that promises a gate cannot be skipped. A sentence says what the gate refuses or
  reminds, never that it is impossible to get around.
- **Command Matrix** (`CommandMatrix.astro`, `/reference/commands/`). Every command spelled for
  every host, from `command-routes.json`, each host's `command_form` and its shipped
  `COMMANDS.md`, with each lane's route. Filters by level, host and word; copies a spelling. Below
  46rem of container the rows become labelled cards.
- **Changelog** (`ChangelogNavigator.astro`, `/changelog/`). One bar per release, oldest first,
  height by entry count on a square-root scale and colour by kind. Filters by kind and word hide
  non-matching entries below and dim the bars of releases without a match; a select jumps to any
  release. Release ids are Starlight's own, computed by slugging every heading on the page.

Rules for all three: complete without JavaScript (the map, tiles, table and timeline are plain
links and text; filters, the decoder, copy and the jump appear only with a script); no storage,
history or network use; one primary meaning per colour (red refuses, blue informs or is agent
activity, green adds, ivory removes); native radios in fieldsets for filters; counts announced
through one polite status region; print shows everything, including entries a filter hides; in
forced colours the chosen filter keeps its label (`forced-color-adjust: none` on system colours,
since Chromium otherwise paints a Canvas backplate over it). A jump or a bar that leads to a
release a filter hides clears the filter first and says so. Verify with
`test/browser/explorers.spec.ts` (decoder, shared messages, decode time, filters, copy, no-script,
forced colours, print, axe, phone overflow and desktop overflow) and inspected captures.

## Glossary terms

`SITE-OVERHAUL.md` S5 lets a term in prose carry its glossary definition. The build makes the
term a link to its glossary entry (`scripts/glossary/rehype-glossary-terms.ts`), and
`src/scripts/glossary-preview.ts` shows the definition beside it. Styles live in
`src/styles/glossary-terms.css`.

- **Which terms.** An author's own link to a glossary entry, `[agents](/glossary/#agent)`, on any
  page; and on a teaching page (concepts, guides, getting started, overview, enforcement, FAQ,
  product tour) the first mention of a term in prose. `scripts/glossary/glossary-terms.ts` decides,
  entry by entry, which spellings name a term. A word that pages also use in other senses (an AI
  agent, a shell command, a release gate, a plan's checkpoints) links only in a phrase that carries
  the glossary's meaning, or only where an author links it. A new glossary entry without a decision
  fails the build.
- **Where never.** Headings, links, code, tables, buttons, summaries, evidence boxes, anything
  marked `not-content` or `data-no-terms`, and the page that explains the term in full.
- **How it reads.** A term keeps the sentence's ink colour with a dotted signal-blue underline, so
  line style as well as colour tells it from an ordinary link; hover and focus make the line
  solid. The card names the term under a small blue `Glossary` kicker and repeats the definition,
  with `code` kept as code. It opens 280 ms after a mouse rests on the term, or at once on keyboard
  focus, below the term or above it when there is no room.
- **Content on hover or focus (WCAG 1.4.13).** The pointer can move onto the card, Escape closes
  it without moving focus, and it stays while either trigger holds it: the pointer on the term
  or the card, or keyboard focus on the term. The card is
  `aria-hidden`; a screen reader hears the definition as the link's description instead, whether
  or not the card is shown. Touch, print and no-JavaScript readers get the link to the glossary
  entry, which is the complete path.

Rules: one glossary (`src/content/docs/glossary.md`), so a preview never says what the glossary
does not; no storage or network use; the card's arrival animates only under
`prefers-reduced-motion: no-preference`; forced colours draw the card in system colours. Verify
with `scripts/glossary/glossary-terms.test.ts` and `test/browser/glossary-preview.spec.ts`
(hover, keyboard focus, Escape, moving onto the card, descriptions, touch, no-script, reduced
motion, forced colours, print, axe and phone width) and inspected captures.

## Learning Path route

`SITE-OVERHAUL.md` S6 opens `/learn/` with the path as a route (`LearningRoute.astro`, styles in
`src/styles/learning-path.css`). The route and each stage section (`LearningStage.astro`) render
from `src/data/learning-path.ts`; the page keeps the `## Stage N` headings, so the table of
contents and anchors do not move.

- **Symbols.** The path is a lane: each stage is a stop in the lane's chevron frame, in steel,
  with its number, and each proof is the diamond, the frame of a decision that is yours, in gold.
  The capstone is a larger gold diamond. Gold appears only at those decisions, including on hover;
  a short signal-blue bar under a stage shows its time against the longest stage, because time
  informs, solid to its least time and fainter to its most. The route's title and the stage
  targets are labels, so they are blue, not the kicker's usual gold.
- **Layout.** One column at every width, the lane on the left, so the order never changes between
  phone and desktop. Above 40rem of container the time moves to the right of each stage.
- **Motion.** None by default. Where `animation-timeline: view()` is supported and motion is
  allowed, the lane draws and the stops arrive as the route scrolls into view. Write scroll-driven
  animation with longhand properties: a minifier folds the `animation` shorthand and
  `animation-timeline` into one shorthand that browsers reject.
- **Times.** Each module shows the time its own page states; a lookup shows none. The stage times
  and the route's total are sums of those.
- **State.** None. The map is links to the stage sections: no script, storage or network use. The
  page says the docs store no completion state; Arbiter Academy is where progress is checked.

Verify with `test/content/learning-path.test.ts`, `test/browser/learning-path.spec.ts` (links and
anchors, the stages below, no script, phone width and axe, reduced motion, print and forced
colours) and inspected captures.
