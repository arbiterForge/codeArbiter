import { describe, expect, it } from 'vitest';
import { rehypeTableShell, stackBelow, STACK_BELOW_MIN } from '../scripts/rehype-table-shell';

type Node = { type?: string; tagName?: string; value?: string; properties?: Record<string, unknown>; children?: Node[] };
const text = (value: string): Node => ({ type: 'text', value });
const el = (tagName: string, children: Node[] = [], properties: Record<string, unknown> = {}): Node => ({ type: 'element', tagName, properties, children });
const guidePath = '/repo/site/src/content/docs/guides/review-and-ship.mdx';
const simple = (): Node => el('table', [el('thead', [el('tr', [el('th', [text('Intent')]), el('th', [text('Host entry')])])]), el('tbody', [el('tr', [el('td', [text('Read a PR')]), el('td', [el('code', [text('/ca:review #123')]), text(' then '), el('a', [text('inspect')], { href: '/reference/commands/review/' })])])])]);
const flatten = (node: Node): string => node.value ?? (node.children ?? []).map(flatten).join('');
function apply(table: Node, path = guidePath): Node {
  const tree = { type: 'root', children: [table] };
  (rehypeTableShell()() as (tree: Node, file: { path: string }) => void)(tree, { path });
  return tree;
}

describe('simple docs-table reflow', () => {
  it('adds labelled rows while preserving one native table and every original cell child', () => {
    const table = simple();
    const cell = table.children![1].children![0].children![1];
    const original = cell.children!;
    const tree = apply(table);
    expect(tree.children![0].properties?.className).toContain('ca-table-shell--stackable');
    expect(table.properties?.role).toBe('table');
    expect(table.properties?.dataCaTable).toBe('stacked');
    expect(cell.properties?.role).toBe('cell');
    expect(cell.children![0]).toMatchObject({ tagName: 'span', properties: { ariaHidden: 'true', dataPagefindIgnore: 'all' } });
    expect(flatten(cell.children![0])).toBe('Host entry');
    expect(cell.children![1].children).toEqual(original);
    expect(cell.children![1].children![2]).toBe(original[2]);
    const header = table.children![0].children![0].children![0];
    expect(header.properties).toMatchObject({ role: 'columnheader', scope: 'col' });
  });
  it('is idempotent, including labels and original content', () => {
    const tree = apply(simple()); const before = JSON.stringify(tree);
    (rehypeTableShell()() as (tree: Node, file: { path: string }) => void)(tree, { path: guidePath });
    expect(JSON.stringify(tree)).toBe(before);
  });
  it('stacks on every docs page, including Windows paths, and leaves Academy and other files alone', () => {
    for (const path of [
      'C:\\repo\\site\\src\\content\\docs\\guides\\example.md',
      '/repo/site/src/content/docs/reference/commands/review.md',
      '/repo/site/src/content/docs/getting-started/compatibility/runtime.mdx',
      '/repo/site/src/content/docs/trust.md',
    ]) {
      expect(apply(simple(), path).children![0].properties?.className, path).toContain('ca-table-shell--stackable');
    }
    // Academy pages render from the Academy's own source; the rest are not docs pages.
    for (const path of [
      '/repo/site/src/content/docs/academy/example.md',
      '/repo/site/src/content/docs/academy/foundations/example.mdx',
      '/repo/site/src/content/blog/example.md',
      '/repo/site/src/content/docs/guides/example.astro',
    ]) {
      expect(apply(simple(), path).children![0].properties?.className, path).toEqual(['ca-table-shell']);
    }
  });
  it.each(['colSpan', 'rowSpan'])('keeps a %s table on its existing scroll path without guessing associations', property => {
    const table = simple(); table.children![1].children![0].children![0].properties = { [property]: 2 };
    expect(apply(table).children![0].properties?.className).toEqual(['ca-table-shell']);
    expect(table.properties?.role).toBeUndefined();
  });
  it('leaves incomplete, empty-header and multi-header structures unchanged', () => {
    for (const mode of ['missing', 'blank', 'multi']) {
      const table = simple();
      if (mode === 'missing') table.children![1].children![0].children!.pop();
      if (mode === 'blank') table.children![0].children![0].children![1].children = [text(' ')];
      if (mode === 'multi') table.children![0].children!.push(el('tr', [el('th', [text('More')])]));
      expect(apply(table).children![0].properties?.className).toEqual(['ca-table-shell']);
    }
  });
  it('stacks a two-way table whose blank corner leaves the first column naming each row', () => {
    const table = simple();
    table.children![0].children![0].children![0].children = [text(' ')];
    const [name, entry] = table.children![1].children![0].children!;
    const original = name.children!;
    expect(apply(table).children![0].properties?.className).toContain('ca-table-shell--stackable');
    // The row's name gets no repeated label, and keeps its own content.
    expect(name.children!.map(child => child.properties?.className)).toEqual([['ca-table-cell-value']]);
    expect(name.children![0].children).toEqual(original);
    expect(flatten(entry.children![0])).toBe('Host entry');
  });
  it('does not overwrite authored header relationships or transform nested tables', () => {
    for (const mode of ['headers', 'scope', 'nested']) {
      const table = simple(); const cell = table.children![1].children![0].children![0];
      if (mode === 'nested') cell.children!.push(simple());
      else cell.properties = { [mode]: mode === 'scope' ? 'row' : 'custom-heading' };
      expect(apply(table).children![0].properties?.className).toEqual(['ca-table-shell']);
    }
  });
});

describe('each table stacks below its own width', () => {
  const row = (...cells: Node[][]) => el('tr', cells.map(children => el('td', children)));
  const headings = (...names: string[]) => names.map(name => el('th', [text(name)]));
  const code = (value: string) => el('code', [text(value)]);
  const sentence = 'Overrides the rendered width when the host reports none of its own';

  it('keeps a table of short names at the phone minimum', () => {
    expect(stackBelow(headings('Event', 'Matcher', 'Script'),
      [row([code('PreToolUse')], [code('Write')], [code('pre-write.py')])])).toBe(STACK_BELOW_MIN);
  });
  it('widens for a long identifier and gives a column of sentences room for a few words a line', () => {
    const narrow = stackBelow(headings('Variable', 'Effect'), [row([code('WIDTH')], [text('Sets it')])]);
    const identifier = stackBelow(headings('Variable', 'Effect'),
      [row([code('FARM_ENTITLEMENT_PROBE_TIMEOUT_MS_AND_MORE_WORDS_STILL')], [text('Sets it')])]);
    const prose = stackBelow(headings('Variable', 'Effect', 'Notes'),
      [row([code('WIDTH')], [text(sentence)], [text(sentence)])]);
    expect(narrow).toBe(STACK_BELOW_MIN);
    expect(identifier).toBeGreaterThan(STACK_BELOW_MIN);
    expect(prose).toBeGreaterThan(STACK_BELOW_MIN);
  });
  it('writes the width on the shell for the stylesheet and for inspection', () => {
    const shell = apply(simple()).children![0];
    expect(shell.properties?.dataCaStackBelow).toBe(String(STACK_BELOW_MIN));
    expect(shell.properties?.style).toBe(`--ca-stack-below: ${STACK_BELOW_MIN}`);
  });
});

describe('long identifiers in a table may wrap after a separator', () => {
  const tableWith = (value: string): Node => el('table', [
    el('thead', [el('tr', [el('th', [text('Variable')]), el('th', [text('Effect')])])]),
    el('tbody', [el('tr', [el('td', [el('code', [text(value)])]), el('td', [text('Sets it')])])]),
  ]);
  const codeOf = (table: Node) => table.children![1].children![0].children![0].children![1].children![0];
  const breaks = (node: Node): string[] => {
    const parts: string[] = []; let current = '';
    for (const child of node.children ?? []) {
      if (child.tagName === 'wbr') { parts.push(current); current = ''; } else current += flatten(child);
    }
    return [...parts, current];
  };

  it.each([
    ['FARM_ENTITLEMENT_PROBE_TIMEOUT_MS', ['FARM_', 'ENTITLEMENT_', 'PROBE_', 'TIMEOUT_', 'MS']],
    ['https://opencode.ai/zen/v1', ['https://opencode.ai/', 'zen/', 'v1']],
    ['--dangerous/--ops/--arbiter', ['--dangerous/', '--ops/', '--arbiter']],
    ['post-write-edit.py', ['post-', 'write-', 'edit.py']],
    ['pre-write.py', ['pre-write.py']],
  ])('%s', (value, expected) => {
    const table = tableWith(value);
    apply(table);
    const code = codeOf(table);
    expect(breaks(code)).toEqual(expected);
    // A break opportunity adds no character: the copied and indexed text is unchanged.
    expect(flatten(code)).toBe(value);
  });
  it('leaves code in a table that keeps the scroll shell alone', () => {
    const table = tableWith('FARM_ENTITLEMENT_PROBE_TIMEOUT_MS');
    apply(table, '/repo/site/src/content/docs/academy/example.md');
    const cell = table.children![1].children![0].children![0];
    expect(cell.children![0].tagName).toBe('code');
    expect(cell.children![0].children).toEqual([text('FARM_ENTITLEMENT_PROBE_TIMEOUT_MS')]);
  });
});
