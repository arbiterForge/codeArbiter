import { createHash } from 'node:crypto';
import { execFileSync, spawnSync } from 'node:child_process';
import { appendFileSync, copyFileSync, cpSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import capture from '../../src/data/context-examples.json';
import { GET } from '../../src/pages/examples/context-observations.json';

const read = (path: string) => readFileSync(path, 'utf8');
const source = (path: string) => read(`../${path}`);
const page = (slug: string) => read(`src/content/docs/concepts/${slug}.mdx`);
const old = (slug: string) => execFileSync('git', ['show', `${capture.source_revision}:site/src/content/docs/concepts/${slug}.md`], { encoding: 'utf8' });

type SourceBindings = { source_sha256: Record<string, string>; source_blobs: Record<string, string> };

function expectSourceBindings(root: string, observed: SourceBindings) {
  for (const [path, hash] of Object.entries(observed.source_sha256)) {
    const bytes = readFileSync(join(root, path));
    expect(createHash('sha256').update(bytes).digest('hex')).toBe(hash);
    const blob = observed.source_blobs[path];
    expect(blob).toMatch(/^[0-9a-f]{40}$/);
    // Capture computes exact-byte identities without writing the object database.
    const actualBlob = execFileSync('git', ['hash-object', '--no-filters', '--stdin'], { cwd: root, input: bytes, encoding: 'utf8' }).trim();
    expect(actualBlob).toBe(blob);
  }
}

describe('C03 actual helper observations', () => {
  it('reproduces the complete capture with native helpers and real Git hashes', () => {
    expect(execFileSync('python3', ['scripts/capture-context-examples.py', '--check'], { encoding: 'utf8', timeout: 20000 }))
      .toContain('matches exact sources');
  }, 15_000);
  it('binds inspected helpers to the exact source and publishes the same data once', async () => {
    expectSourceBindings(resolve('..'), capture);
    const result = GET();
    expect(result.headers.get('Content-Type')).toContain('application/json');
    expect(await result.json()).toEqual(capture);
    expect(capture.evidence_kind).toBe('disposable-helper-observation');
    expect(capture.boundary).toContain('not an installed-host run');
  });
  it('verifies fresh uncommitted helper bytes without storing Git objects', () => {
    const root = mkdtempSync(join(tmpdir(), 'ca-context-source-bindings-'));
    try {
      execFileSync('git', ['init', '--quiet', root]);
      cpSync('../core/pysrc', join(root, 'core/pysrc'), { recursive: true });
      mkdirSync(join(root, 'site/scripts'), { recursive: true });
      copyFileSync('scripts/capture-context-examples.py', join(root, 'site/scripts/capture-context-examples.py'));
      writeFileSync(join(root, '.gitattributes'), '*.py text eol=lf\n');
      appendFileSync(join(root, 'core/pysrc/_readinjectlib.py'), '\r\n# Fresh uncommitted source-binding regression.\r\n');
      const observed: SourceBindings = JSON.parse(execFileSync('python3', [join(root, 'site/scripts/capture-context-examples.py')], { encoding: 'utf8', timeout: 20000 }));
      const expectUnstored = () => {
        for (const blob of Object.values(observed.source_blobs)) {
          expect(spawnSync('git', ['cat-file', '-e', blob], { cwd: root }).status).toBe(1);
        }
      };
      expectUnstored();
      expectSourceBindings(root, observed);
      expectUnstored();
      const path = 'core/pysrc/_readinjectlib.py';
      expect(() => expectSourceBindings(root, { ...observed, source_blobs: { ...observed.source_blobs, [path]: '0'.repeat(40) } })).toThrow();
      appendFileSync(join(root, path), '\n# Changed after capture.\n');
      expect(() => expectSourceBindings(root, observed)).toThrow();
    } finally {
      rmSync(root, { recursive: true, force: true });
    }
  }, 15_000);
  it('composes all four tiers before bounding output rather than picking one winner', () => {
    const overlap = capture.cases.find(item => item.id === 'overlap')!;
    expect(overlap.candidate_pointers.map(pointer => pointer.tier)).toEqual(['security-controls', 'decisions', 'specs', 'standards']);
    for (const pointer of overlap.candidate_pointers) expect(overlap.emitted).toContain(pointer.text);
    expect(overlap.estimated_tokens).toBeLessThanOrEqual(capture.budget.limit);
    expect(overlap.hash_calls).toBe(1);
    expect(overlap.repeated_emitted).toBe(''); expect(overlap.repeat_hash_calls).toBe(0);
  });
  it('suppresses a now-false claim while keeping drift reporting distinct', () => {
    const fresh = capture.cases.find(item => item.id === 'fresh')!;
    const changed = capture.cases.find(item => item.id === 'changed')!;
    expect(fresh.emitted).toContain('declares module syntax');
    expect(changed.emitted).toBe(''); expect(changed.candidate_pointers).toEqual([]);
    expect(capture.drift_after_change).toEqual({ 'tech-stack': [{ path: 'package.json', kind: 'changed' }] });
    expect(capture.provenance_records['tech-stack'].entries[0].hash).not.toBe(capture.changed_source_hashes['package.json']);
  });
  it('retains early silent paths and the estimated pointer-only budget', () => {
    expect(capture.cases.find(item => item.id === 'unmapped')).toMatchObject({ emitted: '', hash_calls: 0 });
    expect(capture.self_read).toEqual({ emitted: '', hash_calls: 0 });
    expect(capture.budget.estimated_tokens).toBeLessThanOrEqual(150);
    expect(capture.budget.proxy).toBe('ceil(character_count / 4)');
    expect(capture.budget.emitted).toContain('Review this governing decision');
    expect(capture.budget.emitted.endsWith('…')).toBe(true);
  });
});

describe('C03 teaching and historical boundaries', () => {
  it('retains each former public heading through the concept source moves', () => {
    // Anchors are lowercase, so a heading may change its capitals (VOICE.md) without breaking a link.
    for (const slug of ['provenance-drift', 'jit-context-injection', 'persona-and-context']) {
      for (const heading of old(slug).match(/^## .+$/gm) ?? []) expect(page(slug).toLowerCase()).toContain(heading.toLowerCase());
    }
    for (const slug of ['persona-research-basis', 'hardening-history']) {
      for (const heading of old(slug).match(/^## .+$/gm) ?? []) expect(read(`src/content/docs/concepts/${slug}.md`).toLowerCase()).toContain(heading.toLowerCase());
    }
  });
  it('keeps advisory read behavior distinct from typed execution authority', () => {
    const jit = page('jit-context-injection');
    for (const phrase of ['ordered collection', 'not a first-match-only switch', 'ceil(character_count / 4)', 'deduplication epoch', 'diagnostic is not a spec pointer', 'independent authorized work', 'draft, ready and approved specs']) expect(jit).toContain(phrase);
    expect(source('core/pysrc/pre-read.py')).toContain('except Exception');
    expect(source('core/pysrc/_readinjectlib.py')).toContain('"governance_state"');
    expect(jit).toContain("does not parse that document into a complete security map");
  });
  it('does not promise universal provenance or silently convert missing data to fresh', () => {
    const provenance = page('provenance-drift');
    for (const phrase of ['drift_trigger', 'before', 'missing', 'interview', 'defer', 'silence']) expect(provenance.toLowerCase()).toContain(phrase.toLowerCase());
    const curated = read('src/curated/skills/context-check.md');
    expect(curated).not.toContain('commits ago'); expect(curated).not.toContain('auth/**');
    expect(curated).toContain('not repaired by re-baselining');
    expect(source('core/surface/skills/context-check/SKILL.md')).toContain('No staging, no commits here');
  });
  it('names the report writer exception and keeps role labels from becoming isolation proof', () => {
    const roles = page('persona-and-context');
    for (const phrase of ['classification: reviewer', 'checkpoint-aggregator', 'ERRORED', 'DEFERRED', 'SessionStart', 'ticket', 'host-provided threads']) expect(roles).toContain(phrase);
    const writer = source('core/surface/agents/checkpoint-aggregator.md');
    expect(writer).toMatch(/tools:.*Write/);
    expect(source('core/pysrc/session-start.py')).toContain('persona injection REMOVED');
    expect(source('core/pysrc/prompt-submit.py')).toContain('_compose_persona');
    expect(roles).toContain('initial="task"');
  });
  it('preserves every current packaged-role destination and its actual isolation boundary', () => {
    const roles = page('persona-and-context');
    const reference = roles.match(/<details data-role-reference="packaged-charters">([\s\S]*?)<\/details>/)?.[1] ?? '';
    const charters = readdirSync('../plugins/ca-codex/agents')
      .filter(name => name.endsWith('.md') && name !== 'INDEX.md')
      .map(name => name.slice(0, -3)).sort();
    const links = [...reference.matchAll(/\]\(\/reference\/agents\/([^/]+)\/\)/g)].map(match => match[1]).sort();
    expect(links).toEqual(charters);
    expect(reference).toContain('lookup destinations, not additional commands');
    expect(reference).toContain('still determines which roles participate');
    expect(roles).toContain('An allowed inline fallback is a particular contract exception');
    expect(roles).toContain('not evidence of enforced read-only isolation on every path');
    expect(reference).toContain('writer remains distinct from the read-only funnel');
    expect(roles).not.toContain('Every reviewer is read-only by construction');
    expect(roles).not.toContain('Three agents carry write tools');
  });
  it('preserves the historical bibliography verbatim without current benchmark claims', () => {
    const current = read('src/content/docs/concepts/persona-research-basis.md');
    const references = old('persona-research-basis').match(/^\d+\. .+$/gm)!;
    expect(references).toHaveLength(20);
    references.forEach(reference => expect(current).toContain(reference));
    expect(current).toContain('not a live benchmark');
    expect(current).toContain(capture.source_revision);
    expect(current).toContain('not rerun or independently revalidated');
    const hardening = read('src/content/docs/concepts/hardening-history.md');
    expect(hardening).toContain('v2.5.2 (2026-06-25)');
    expect(hardening).not.toContain('eliminated by construction');
    expect(hardening).toContain('archival sweep');
    expect(hardening).toContain('not acquire and rerun');
  });
  it('keeps C03 in the existing PR and C04 open rather than closing the program', () => {
    const plan = read('CONCEPTS-OVERHAUL.md');
    expect(plan).toContain('C03 baseline'); expect(plan).toContain('/pull/859');
    expect(plan).toContain('### C04: diagram propagation');
    expect(plan).toContain('Status: IMPLEMENTED_PENDING_REVIEW');
    expect(plan).toContain('separate stacked review over the still-open C02/C03 PR #859');
    expect(plan).toContain('aggregate CI remain requirements');
    expect(read('reviews/CONCEPTS-C03-SOURCES.md')).toContain('Existing C02 contradictions remain open');
  });
  it('aligns generated pointer semantics and user-space arrowheads across all assets', () => {
    const tiers = read('public/diagrams/four-tier-map.svg');
    expect(tiers).toContain('ALL APPLICABLE ENTRIES');
    expect(tiers).not.toContain('Inject highest-priority pointer');
    expect(tiers).toContain('character proxy');
    const drift = read('public/diagrams/provenance-drift-flow.svg');
    expect(drift).toContain('Before commit'); expect(drift).toContain('neither stages nor commits');
    const generator = read('scripts/generate-diagrams.ts');
    expect(generator).not.toContain('markerUnits="strokeWidth"');
    expect(generator).toContain('refX="9" refY="4"');
  });
});
