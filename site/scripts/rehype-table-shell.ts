/** Keep native table markup; a simple docs table can also reflow by row on a narrow column.
 * The scroll shell remains for complex tables and for Academy pages, which render from the
 * Academy's own source. This build-time transform changes presentation, not content.
 */
interface HastNode {
  type?: string;
  tagName?: string;
  value?: string;
  properties?: Record<string, unknown>;
  children?: HastNode[];
}

function classNames(node: HastNode): string[] {
  const value = node.properties?.className;
  if (Array.isArray(value)) return value.filter((item): item is string => typeof item === 'string');
  return typeof value === 'string' ? value.split(/\s+/) : [];
}

function elements(node: HastNode): HastNode[] {
  return (node.children ?? []).filter(child => child.type === 'element');
}

function plainText(node: HastNode): string {
  return node.type === 'text' ? node.value ?? '' : (node.children ?? []).map(plainText).join('');
}

/** Require unambiguous single-row column headers; do not guess complex associations.
 * Only the corner may be blank: in a two-way table the first column names each row. */
function simpleRows(table: HastNode): { headings: HastNode[]; bodies: HastNode[] } | undefined {
  const parts = elements(table);
  if (parts.length !== 2 || parts[0].tagName !== 'thead' || parts[1].tagName !== 'tbody') return;
  const headerRows = elements(parts[0]);
  if (headerRows.length !== 1 || headerRows[0].tagName !== 'tr') return;
  const headings = elements(headerRows[0]);
  if (headings.length < 2 || headings.some((cell, column) => cell.tagName !== 'th' ||
      (column > 0 && !plainText(cell).trim()))) return;
  const bodies = elements(parts[1]);
  if (!bodies.length || bodies.some(row => row.tagName !== 'tr' || elements(row).length !== headings.length ||
      elements(row).some(cell => cell.tagName !== 'td'))) return;
  const ambiguous = (node: HastNode): boolean => {
    const props = node.properties ?? {};
    return ['colSpan', 'rowSpan', 'headers', 'scope', 'role'].some(key => props[key] !== undefined) ||
      elements(node).some(child => child.tagName === 'table' || ambiguous(child));
  };
  if (ambiguous(table)) return;
  return { headings, bodies };
}

/* Each simple table stacks below its own width: the width at which its columns stop fitting.
 * The build estimates that width from the text a cell cannot break, in rem, so a table of short
 * names keeps its columns on a laptop while a table of long identifiers stacks before it would
 * scroll. The figures fit the site's type: Manrope at 0.875rem in cells, JetBrains Mono at
 * 0.8125rem in inline code, and uppercase mono at 0.68rem in column headers. A browser test checks
 * that no simple table scrolls sideways at phone, tablet and desktop widths. */
const PROSE_CHAR = 0.5;
const CODE_CHAR = 0.49;
const CODE_EDGE = 0.6;
const HEAD_CHAR = 0.48;
const CELL_PAD = 1.8;
/** A column of sentences needs room for a few words a line, not just its longest word. */
const PROSE_FLOOR = 10;
const PROSE_WORDS = 5;
/** Below this every simple table stacks, so a phone in portrait always reads rows. */
export const STACK_BELOW_MIN = 30;

type Piece = { text: string; code: boolean };

function pieces(node: HastNode, code = false): Piece[] {
  if (node.type === 'text') return [{ text: node.value ?? '', code }];
  // A line break and a word-break opportunity both end a run.
  if (node.tagName === 'br' || node.tagName === 'wbr') return [{ text: ' ', code }];
  return (node.children ?? []).flatMap(child => pieces(child, code || node.tagName === 'code'));
}

/* A long identifier, path or URL in a cell may wrap after a separator, so it does not hold its
 * whole column open. <wbr> adds a break opportunity and no character: the copied text, the search
 * index and what a screen reader hears are unchanged. A short token never breaks, and a break
 * follows a separator only between other characters, so no line ends on "--" or splits "//".
 * A line may start with a flag: "--dangerous/" then "--ops". */
const LONG_TOKEN = 14;
const SEPARATOR = /(?<=[^\s_/|=-])[_/|=-](?=[^\s_/|=])/g;

function breakable(text: string): HastNode[] {
  const out: HastNode[] = [];
  for (const token of text.split(/(\s+)/)) {
    if (!token) continue;
    if (token.length < LONG_TOKEN || /^\s+$/.test(token)) { out.push({ type: 'text', value: token }); continue; }
    let start = 0;
    for (const match of token.matchAll(SEPARATOR)) {
      const end = (match.index ?? 0) + match[0].length;
      out.push({ type: 'text', value: token.slice(start, end) },
        { type: 'element', tagName: 'wbr', properties: {}, children: [] });
      start = end;
    }
    out.push({ type: 'text', value: token.slice(start) });
  }
  // Rejoin neighbouring text, so a cell keeps as few text nodes as it can.
  return out.reduce<HastNode[]>((joined, node) => {
    const last = joined[joined.length - 1];
    if (node.type === 'text' && last?.type === 'text') last.value = `${last.value}${node.value}`;
    else joined.push(node);
    return joined;
  }, []);
}

function softenCode(node: HastNode): void {
  for (const child of node.children ?? []) {
    if (child.type !== 'element') continue;
    if (child.tagName === 'code') {
      child.children = (child.children ?? []).flatMap(part => part.type === 'text' ? breakable(part.value ?? '') : [part]);
    } else {
      softenCode(child);
    }
  }
}

/** The widest run of text with no break opportunity, in rem. A line breaks at whitespace, and
 * in prose after a hyphen between letters, as browsers break "since-checkpoint". */
function widestRun(cell: HastNode, char = PROSE_CHAR): number {
  let widest = 0;
  let run = 0;
  let codeInRun = false;
  const close = () => {
    widest = Math.max(widest, run + (codeInRun ? CODE_EDGE : 0));
    run = 0; codeInRun = false;
  };
  for (const piece of pieces(cell)) {
    for (const part of piece.text.split(/(\s+)/)) {
      if (!part) continue;
      if (/^\s+$/.test(part)) { close(); continue; }
      const words = piece.code ? [part] : part.split(/(?<=[A-Za-z0-9]-)(?=[A-Za-z])/);
      words.forEach((word, index) => {
        if (index) close();
        run += word.length * (piece.code ? CODE_CHAR : char);
        codeInRun ||= piece.code;
      });
    }
  }
  close();
  return widest;
}

function hasProse(cell: HastNode): boolean {
  const words = pieces(cell).filter(piece => !piece.code).map(piece => piece.text).join(' ').trim();
  return words.split(/\s+/).filter(Boolean).length >= PROSE_WORDS;
}

/** Each column's estimated need, in rem: its widest unbreakable run, or room for sentences. */
export function columnNeeds(headings: HastNode[], bodies: HastNode[]): number[] {
  return headings.map((heading, column) => {
    const cells = bodies.map(row => elements(row)[column]);
    const content = Math.max(widestRun(heading, HEAD_CHAR), ...cells.map(cell => widestRun(cell)));
    return Math.max(content, cells.some(hasProse) ? PROSE_FLOOR : 0) + CELL_PAD;
  });
}

/** The container width, in whole rem, below which the table stacks rather than scroll. */
export function stackBelow(headings: HastNode[], bodies: HastNode[]): number {
  const need = columnNeeds(headings, bodies).reduce((sum, width) => sum + width, 0);
  return Math.max(STACK_BELOW_MIN, Math.ceil(need + 1));
}

/** One content tree serves both views; visible mobile labels are not duplicate AT/search text.
 * Returns the width the table stacks below, or 0 when the table is not simple. */
function addRowLabels(table: HastNode): number {
  const shape = simpleRows(table);
  if (!shape) return 0;
  for (const row of shape.bodies) softenCode(row);
  const below = stackBelow(shape.headings, shape.bodies);
  table.properties = { ...table.properties, role: 'table', dataCaTable: 'stacked' };
  for (const section of elements(table)) {
    section.properties = { ...section.properties, role: 'rowgroup' };
    for (const row of elements(section)) row.properties = { ...row.properties, role: 'row' };
  }
  shape.headings.forEach(heading => {
    heading.properties = { ...heading.properties, role: 'columnheader', scope: 'col' };
  });
  for (const row of shape.bodies) {
    elements(row).forEach((cell, column) => {
      cell.properties = { ...cell.properties, role: 'cell' };
      const original = cell.children ?? [];
      const label = plainText(shape.headings[column]).trim();
      cell.children = [
        // A blank corner has no words to repeat, so the row's name stands alone.
        ...(label ? [{ type: 'element', tagName: 'span', properties: {
          className: ['ca-table-cell-label'], ariaHidden: 'true', dataPagefindIgnore: 'all',
        }, children: [{ type: 'text', value: label }] }] : []),
        { type: 'element', tagName: 'div', properties: { className: ['ca-table-cell-value'] }, children: original },
      ];
    });
  }
  return below;
}

function wrapTables(node: HastNode, stack: boolean): void {
  if (!Array.isArray(node.children)) return;
  for (let index = 0; index < node.children.length; index++) {
    const child = node.children[index];
    const alreadyWrapped = classNames(node).includes('ca-table-shell');
    if (child.type === 'element' && child.tagName === 'table' && !alreadyWrapped) {
      const below = stack ? addRowLabels(child) : 0;
      node.children[index] = {
        type: 'element', tagName: 'div',
        properties: below
          ? { className: ['ca-table-shell', 'ca-table-shell--stackable'], dataCaStackBelow: String(below),
              style: `--ca-stack-below: ${below}` }
          : { className: ['ca-table-shell'] },
        children: [child],
      };
      continue;
    }
    wrapTables(child, stack);
  }
}

/** Astro supplies the source VFile for both Markdown and MDX, including subpath builds. */
export function rehypeTableShell() {
  // Named, so the configured plugin order can be checked (test/astro-config.test.ts).
  return function tableShell() {
    return (tree: HastNode, file?: { path?: string }) => {
      const path = file?.path?.replaceAll('\\', '/') ?? '';
      const docs = /(?:^|\/)src\/content\/docs\/(?!academy\/)(?:[^/]+\/)*[^/]+\.mdx?$/.test(path);
      wrapTables(tree, docs);
    };
  };
}
