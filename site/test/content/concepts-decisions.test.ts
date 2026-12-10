import { readFileSync } from 'node:fs';
import { execFileSync } from 'node:child_process';
import { describe, expect, it } from 'vitest';
import { adrCases, auditCases, cellVerdicts, cellVerdictText, decisionRoutes, evidenceSources, evidenceSourceRevision,
  smartsExample, validateDecisionEvidence, type LensCell } from '../../scripts/decision-evidence';
import { checkpointMap } from '../../scripts/execution-maps/checkpoint';
import { validateExecutionMap } from '../../scripts/execution-maps/model';
import { renderChapterSvg } from '../../scripts/execution-maps/render';

const read = (path: string) => readFileSync(path, 'utf8');
const page = (slug: string) => read(`src/content/docs/concepts/${slug}.mdx`);
const baseline = (path: string) => execFileSync('git', ['show', `${evidenceSourceRevision}:${path}`], { encoding: 'utf8' });

describe('C02 source and evidence distinctions', () => {
  it('binds editorial claims to inspected current and pinned canonical source', () => {
    expect(validateDecisionEvidence()).toEqual([]);
    for (const source of Object.values(evidenceSources)) {
      expect(read(`../${source.path}`)).toContain("currentQuote" in source ? source.currentQuote : source.quote);
      const revision = 'revision' in source ? source.revision : evidenceSourceRevision;
      expect(execFileSync('git', ['show', `${revision}:${source.path}`], { encoding: 'utf8' })).toContain(source.quote);
    }
  });
  it('retains every former public section heading when the source moves to MDX', () => {
    for (const slug of ['smarts', 'adrs', 'checkpoints', 'auditability']) {
      const old = baseline(`site/src/content/docs/concepts/${slug}.md`);
      // Anchors are lowercase, so a heading may change its capitals (VOICE.md) without breaking a link.
      for (const heading of old.match(/^## .+$/gm) ?? []) expect(page(slug).toLowerCase()).toContain(heading.toLowerCase());
    }
  });
  it('uses six even-handed non-numeric lenses with valid short cells', () => {
    expect(smartsExample.lenses.map(lens => lens.name)).toEqual(['Scalable','Maintainable','Available','Reliable','Testable','Securable']);
    expect(smartsExample.lenses.every(lens => lens.cells.length === smartsExample.options.length)).toBe(true);
    for (const lens of smartsExample.lenses) for (const cell of lens.cells) {
      expect(cellVerdicts).toContain(cell.verdict);
      expect(cell.reason.split(/\s+/).length).toBeLessThanOrEqual(20);
    }
    expect(smartsExample.scenario).toContain('Illustrative');
    expect(smartsExample.intent).toContain('cannot reopen');
  });
  it('rejects broken destinations and incomplete evidence case data rather than hiding it', () => {
    const original = adrCases[0].href;
    try { adrCases[0].href = '//untrusted.invalid'; expect(validateDecisionEvidence()).toContain('invalid continuation'); }
    finally { adrCases[0].href = original; }
    const label = auditCases[0].label;
    try { auditCases[0].label = ''; expect(validateDecisionEvidence()).toContain('incomplete case'); }
    finally { auditCases[0].label = label; }
    expect(validateDecisionEvidence()).toEqual([]);
  });
  it('distinguishes in-scope sprint methods from user-owned reconciliation choices', () => {
    const smarts = page('smarts').replace(/\s+/g, ' ');
    for (const phrase of ['recorded-intent check', 'Step 0 applies to sprint and brainstorming', 'moderate and tied in-scope choices', 'existing typed plan writer', 'no separate artifact approval or method grant', 'Reuse checks and review conclusions', 'Artifact-section-hash']) expect(smarts).toContain(phrase);
    expect(smarts).not.toMatch(/`delegate-methods`|`smarts-apply`|pair's required approvals/);
    expect(decisionRoutes.map(route => route.id)).toEqual(['reconcile','sprint']);
    expect(decisionRoutes[0].endpoint).toContain('separately directed');
    expect(decisionRoutes[1].endpoint).toContain('not an autonomous merge');
    const sprintSteps = decisionRoutes[1].steps.map(step => step.detail).join(' ');
    expect(sprintSteps).toContain('existing authorization');
    expect(sprintSteps).toContain('material decisions');
    expect(sprintSteps).not.toMatch(/additional scoped grant|Satisfy the actual installed approval requirements|each auto-decision/);
  });
  it('separates governance, immutable record identity and derived current delivery', () => {
    const adr = page('adrs');
    for (const phrase of ['full filename stem', 'adr-lifecycle.jsonl', 'Accepted/Planned', 'unsealed baseline', 'Partial', 'expiry', 'source ancestry']) expect(adr).toContain(phrase);
    expect(adrCases.map(item => item.id)).toEqual(['accepted','implemented','verified','stale']);
    expect(read('../core/pysrc/_adrlifecycle.py')).toContain('claim_scope');
    expect(read('../core/pysrc/_adrlifecyclegit.py')).toContain('source_ancestry');
  });
  it('keeps report persistence and the override counter separate from verdict and acceptance', () => {
    const checkpoint = page('checkpoints');
    for (const phrase of ['verdict-aggregator', 'separate caller-owned step', 'bare integer', 'historical rows remain', 'It does not write', 'no promotion sign-off']) expect(checkpoint).toContain(phrase);
    const curated = read('src/curated/commands/checkpoint.md');
    expect(curated).toContain('verdict-aggregator');
    expect(curated).toContain('incomplete-unit result');
    expect(curated).not.toContain('finding-triage` then `checkpoint-aggregator');
  });
  it('does not turn packet assembly into historical reconstruction or missing evidence into none', () => {
    const audit = page('auditability');
    for (const phrase of ['small-lane classifications', 'currently unresolved', 'most recent', 'integer override-count baseline', '`source_commit`', '`recorded_at`', '`worktree_dirty`', 'ancestor of HEAD', 'labelled redacted derivative', 'not a byte-exact copy']) expect(audit).toContain(phrase);
    expect(audit).not.toContain('source-contract discrepancy');
    expect(read('src/curated/commands/audit.md')).toContain('not a commit or date');
    const record = read('reviews/CONCEPTS-C02-SOURCES.md');
    expect(record).toContain('State: OPEN'); expect(record).toContain('last-checkpoint');
    expect(record).toContain('not documentation-closed');
  });
});

describe('periodic checkpoint map', () => {
  it('has seven complete source-owned steps and the actual non-delivery endpoint', () => {
    expect(validateExecutionMap(checkpointMap)).toEqual([]);
    const nodes = checkpointMap.chapters.flatMap(chapter => chapter.nodes);
    expect(nodes.map(node => node.id)).toEqual(['sweep-entry','sweep-dispatch','sweep-reviewers','sweep-triage','sweep-verdict','sweep-write','sweep-return']);
    for (const source of Object.values(checkpointMap.sources)) expect(read(`../${source.path}`)).toContain(source.quote);
    expect(checkpointMap.outcome).toContain('No code repair, commit, PR');
    expect(nodes[6].detail).toContain('not a second invocation');
  });
  it('rejects loss of the verdict-before-writer boundary', () => {
    const altered = structuredClone(checkpointMap);
    altered.chapters[1].nodes.reverse();
    expect(validateExecutionMap(altered)).toContain('unknown or unordered chapter edge');
  });
  it('renders each distinct node once with continuous ordinal labels', () => {
    const svg = checkpointMap.chapters.map((chapter,i) => renderChapterSvg(chapter,`checkpoint-test-${i}`,i*4)).join('');
    expect(svg.match(/data-map-node=/g)).toHaveLength(7);
    expect(svg).toContain('Commands'); expect(svg).toContain('Skills'); expect(svg).toContain('Agents');
    expect(svg).toContain('>07</text>');
    expect(svg).not.toContain('/ca:pr');
  });
});


describe('ADR owner modes', () => {
  it('documents a read-only status path without authoring prerequisites', () => {
    const owner = read('src/curated/skills/decision-lifecycle.md').replace(/\s+/g, ' ');
    expect(owner).toContain('A status request reads existing records without loading the authoring procedure.');
    expect(owner).toContain('does not create a missing decisions directory');
    expect(owner).toContain('only after explicit intent and');
    expect(owner).not.toContain('3. (Status mode)');
  });
  it('preserves numeric-selector ambiguity and reports full-stem delivery state', () => {
    const status = read('src/curated/commands/adr-status.md');
    expect(status).toContain('exactly one full filename stem');
    expect(status).toContain('No match or multiple matches is reported');
    expect(status).toContain('delivery: Accepted/Planned');
    expect(status).toContain('Illustrative report, not a captured run');
    expect(status).not.toMatch(/- ADR-\d{4} —/);
  });
  it('keeps command and natural-language authoring under the same attribution gate', () => {
    const author = read('src/curated/commands/adr.md');
    expect(author).toContain('The explicit entry and a direct request to record a decision use the same owner.');
    expect(author).toContain('on-demand authoring procedure');
    expect(author).toContain('explicit instruction');
    expect(author).not.toContain('`/adr` is the only path that can arm it');
  });
});


describe('D14 owner and operator guidance', () => {
  it('teaches report-only scope without adding a decision interview', () => {
    const command = read('src/curated/commands/reconcile.md');
    const skill = read('src/curated/skills/decision-variance.md');
    for (const text of [command, skill]) {
      expect(text).toContain('scoped');
      expect(text).toContain('Report-only');
      expect(text).toContain('separately authorized');
      expect(text).not.toContain('Route to /ca:adr');
    }
    expect(command).toContain('unrelated decomposition files are not prerequisites');
    expect(skill).toContain('without file changes or a decision interview');
    expect(decisionRoutes[0].steps[0].detail).toContain('full or named scope');
  });
  it('teaches append-only stale ratification and preserves selected continuation', () => {
    const command = read('src/curated/commands/reconcile.md');
    const skill = read('src/curated/skills/decision-variance.md');
    expect(command).toContain('never edits the old entry');
    expect(command).toContain('without another routing menu');
    expect(skill).toContain('does not duplicate a choice');
    expect(skill).toContain('does not restrict delegated sprint methods');
  });
});

// Top-level so its exact name is the plan's required test name (no describe prefix).
it('renders an Unknown SMARTS cell', () => {
  expect(cellVerdicts).toEqual(['Strong', 'Adequate', 'Weak', 'Indifferent', 'Unknown']);
  const critical: LensCell = { verdict: 'Unknown', reason: 'No export latency measurement exists yet.',
    missingObservation: 'p95 export latency at 50 searches', decisionCritical: true };
  expect(cellVerdictText(critical)).toBe('Unknown — missing: p95 export latency at 50 searches (decision-critical).');
  expect(cellVerdictText({ ...critical, decisionCritical: false })).toContain('(not decision-critical)');
  expect(cellVerdictText({ verdict: 'Strong', reason: 'Measured.' })).toBe('Strong.');
  expect(read('src/components/SmartsComparison.astro')).toContain('{cellVerdictText(cell)}');
});

// Top-level for the same reason: the plan names this exact test.
it('explains SMARTS depths, Unknown and authority', () => {
  const smarts = page('smarts').replace(/\s+/g, ' ');
  const sectionOf = (heading: string) => {
    const start = smarts.indexOf(heading);
    expect(start, `${heading} section`).toBeGreaterThanOrEqual(0);
    const next = smarts.slice(start + heading.length).search(/ ##+ /);
    return next < 0 ? smarts.slice(start) : smarts.slice(start, start + heading.length + next);
  };
  const depths = sectionOf('## Three depths');
  const order = ['**Scan**', '**Comparison**', '**Delegated decision**'].map(depth => depths.indexOf(depth));
  expect(order.every(index => index >= 0)).toBe(true);
  expect(order).toEqual([...order].sort((a, b) => a - b));
  for (const phrase of ['changes the presentation only', 'only when two or more are materially',
    'and no table', 'dispatches no grader or scout', 'does not authorize anything by itself',
    'SMARTS: no material solution choice',
    'only after the root cause is confirmed']) expect(depths).toContain(phrase);
  const unknown = sectionOf('### Unknown is not Indifferent');
  for (const phrase of ['**Indifferent** is a finding', '**Unknown** is an admission', 'names its missing observation',
    'decision-critical', 'never quietly becomes Indifferent', 'blocks a strong recommendation',
    'cannot bypass a hard gate or manufacture authority']) expect(unknown).toContain(phrase);
  expect(sectionOf('## Context before verdicts')).toContain('creates no new project or configuration file');
  expect(sectionOf('## Verdicts and strength')).toContain('**Weak**, **Indifferent** or **Unknown**');
  for (const phrase of ['SMARTS grants no approval.', 'non-SMARTS considerations',
    'Interactive reconciliation needs an explicit user choice.']) expect(smarts).toContain(phrase);
  expect(smarts).not.toMatch(/Indifferent when[^.]*uncertain/);
});
