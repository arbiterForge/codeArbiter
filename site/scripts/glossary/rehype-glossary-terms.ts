/** rehype-glossary-terms.ts - glossary terms carry their definition, which
 * `src/scripts/glossary-preview.ts` shows on hover or keyboard focus.
 *
 * Two kinds of term link get the definition:
 * - an author's own link to a glossary entry, `[agents](/glossary/#agent)`, on any page;
 * - on a teaching page (concepts, guides, getting started, overview, enforcement, FAQ, product
 *   tour), the first mention of a term in prose, for the spellings that `glossary-terms.ts` says
 *   name it safely.
 * Without JavaScript the term is an ordinary link to its glossary entry, so the reading path is
 * complete. The page's words do not change: only a link is added around them.
 *
 * First mentions are found only in prose. Headings, links, code, tables, buttons, summaries,
 * evidence boxes and anything marked `not-content` or `data-no-terms` are left alone, and so is a
 * term on the page that explains it in full (the glossary's own "See …" pointer).
 *
 * Deliberately dependency-free, like the other rehype plugins here.
 */
import { loadGlossaryTerms, type GlossaryTerm } from "./glossary-terms";

interface HastNode {
  type: string;
  tagName?: string;
  name?: string | null;
  value?: string;
  properties?: Record<string, unknown>;
  attributes?: { type: string; name?: string; value?: unknown }[];
  children?: HastNode[];
}

/** Pages that teach rather than look up get first-mention links: concepts, guides, getting
 * started, and the overview, enforcement, FAQ and product-tour pages. */
const SCOPE = /^(?:(?:concepts|guides|getting-started)(?:\/|$)|(?:overview|enforcement|faq|product-tour)$)/;
const GLOSSARY_HREF = /^\/glossary\/#([a-z0-9-]+)$/;

const SKIP_TAGS = new Set([
  "a", "abbr", "button", "code", "dfn", "h1", "h2", "h3", "h4", "h5", "h6", "kbd", "label",
  "pre", "samp", "script", "select", "style", "summary", "svg", "table", "textarea", "var",
]);
const SKIP_CLASSES = ["not-content", "ca-evidence", "ca-term", "expressive-code"];

const classList = (node: HastNode): string[] => {
  const value = node.properties?.className;
  if (Array.isArray(value)) return value.map(String);
  return typeof value === "string" ? value.split(/\s+/) : [];
};

function skipped(node: HastNode): boolean {
  if (node.type === "element") {
    if (SKIP_TAGS.has(node.tagName ?? "")) return true;
    if (node.properties && ("dataNoTerms" in node.properties || "data-no-terms" in node.properties)) return true;
    return classList(node).some((name) => SKIP_CLASSES.includes(name));
  }
  if (node.type === "mdxJsxFlowElement" || node.type === "mdxJsxTextElement") {
    // MDX keeps HTML written in a page, such as <details> and <summary>, as JSX, so the same tag
    // and class rules apply to it. A component's children are the page's own prose (an Aside, a
    // Steps list), so they are read unless the component opts out.
    const attributes = node.attributes ?? [];
    if (attributes.some((attribute) => attribute.name === "data-no-terms")) return true;
    if (SKIP_TAGS.has(node.name ?? "")) return true;
    const classes = attributes.find((attribute) => attribute.name === "class" || attribute.name === "className")?.value;
    return typeof classes === "string" && classes.split(/\s+/).some((name) => SKIP_CLASSES.includes(name));
  }
  // Raw HTML and MDX expressions are not prose this plugin can read safely.
  return node.type === "raw" || node.type === "mdxFlowExpression" || node.type === "mdxTextExpression" || node.type === "mdxjsEsm";
}

/** The content id of a page from its file path: `.../src/content/docs/guides/index.mdx` → `guides`. */
export function contentId(path: string | undefined): string | undefined {
  const match = path ? /src\/content\/docs\/(.+?)\.mdx?$/.exec(path.replace(/\\/g, "/")) : null;
  return match ? match[1].replace(/(?:^|\/)index$/, "") : undefined;
}

const escapeRe = (value: string) => value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

/** One matcher per page: every form of every term the page may link, longest first. */
function matcher(terms: GlossaryTerm[]) {
  const forms = new Map<string, { term: GlossaryTerm; form: string }>();
  for (const term of terms) for (const form of term.forms) forms.set(form.toLowerCase(), { term, form });
  const alternatives = [...forms.values()].map(({ form }) => form).sort((a, b) => b.length - a.length).map(escapeRe);
  const re = new RegExp(`(?<![\\p{L}\\p{N}_\\-/:.$@#\\\\])(?:${alternatives.join("|")})(?![\\p{L}\\p{N}_\\-/])(?!\\.[\\p{L}\\p{N}])`, "giu");
  return { re, forms };
}

function termData(term: GlossaryTerm): Record<string, unknown> {
  return { dataTerm: term.slug, dataTermName: term.term, dataTermDef: term.definition };
}

function termLink(term: GlossaryTerm, text: string): HastNode {
  return {
    type: "element",
    tagName: "a",
    properties: { href: `/glossary/#${term.slug}`, className: ["ca-term"], ...termData(term) },
    children: [{ type: "text", value: text }],
  };
}

/** How many characters before a mention a `notAfter` rule reads. */
const CONTEXT_CHARS = 40;

/** Phrasing elements: the words before a mention carry into them. */
const INLINE_TAGS = new Set(["a", "abbr", "b", "bdi", "bdo", "cite", "code", "data", "del", "dfn", "em", "i", "ins", "kbd", "mark", "q", "s", "samp", "small", "span", "strong", "sub", "sup", "time", "u", "var"]);

/** A node's text, as a reader sees it. */
function textOf(node: HastNode): string {
  return node.type === "text" ? node.value ?? "" : (node.children ?? []).map(textOf).join("");
}

/** Give an author's own glossary links the definition. Returns the slugs they cover. */
export function decorateGlossaryLinks(tree: HastNode, terms: GlossaryTerm[]): Set<string> {
  const bySlug = new Map(terms.map((term) => [term.slug, term]));
  const covered = new Set<string>();
  const walk = (node: HastNode) => {
    if (node.type === "element" && node.tagName === "a") {
      const href = node.properties?.href;
      const term = typeof href === "string" ? bySlug.get(GLOSSARY_HREF.exec(href)?.[1] ?? "") : undefined;
      if (term) {
        node.properties = { ...node.properties, className: [...new Set([...classList(node), "ca-term"])], ...termData(term) };
        covered.add(term.slug);
      }
    }
    for (const child of node.children ?? []) walk(child);
  };
  walk(tree);
  return covered;
}

/** Link first mentions in one page's tree, skipping terms in `used`. Returns the slugs it
 * linked, in page order. */
export function linkGlossaryTerms(tree: HastNode, page: string, terms: GlossaryTerm[], used = new Set<string>()): string[] {
  const path = `/${page}${page ? "/" : ""}`;
  const eligible = terms.filter((term) => term.forms.length > 0 && term.home !== path && !used.has(term.slug));
  if (eligible.length === 0) return [];
  const { re, forms } = matcher(eligible);
  const linked = new Set<string>();
  const order: string[] = [];

  // `before` is the text that precedes this node in its block, code included, so a word that
  // rules a term out still counts when it sits in a code span or another inline element.
  const splitText = (value: string, before: string): HastNode[] | null => {
    const out: HastNode[] = [];
    let cursor = 0;
    re.lastIndex = 0;
    let match: RegExpExecArray | null;
    while ((match = re.exec(value)) !== null) {
      const found = forms.get(match[0].toLowerCase());
      if (!found || linked.has(found.term.slug)) continue;
      // A form written with a capital (ADR, SMARTS, Feature Forge) must match as written.
      if (/[A-Z]/.test(found.form) && match[0] !== found.form) continue;
      if (found.term.notAfter?.test((before + value.slice(0, match.index)).slice(-CONTEXT_CHARS))) continue;
      linked.add(found.term.slug);
      order.push(found.term.slug);
      if (match.index > cursor) out.push({ type: "text", value: value.slice(cursor, match.index) });
      out.push(termLink(found.term, match[0]));
      cursor = match.index + match[0].length;
      if (linked.size === eligible.length) break;
    }
    if (cursor === 0) return null;
    if (cursor < value.length) out.push({ type: "text", value: value.slice(cursor) });
    return out;
  };

  // The words before a mention, kept to the window a rule reads, flow into inline elements such as
  // emphasis, so `git` followed by *hooks* is ruled out, but not from one block into the next.
  const keep = (text: string) => text.slice(-CONTEXT_CHARS);
  // An MDX expression renders words the build cannot read, so no context reaches past one.
  const after = (context: string, node: HastNode): string => {
    if (node.type === "mdxTextExpression" || node.type === "mdxFlowExpression") return "";
    if (node.type === "text") return keep(context + (node.value ?? ""));
    return (node.children ?? []).reduce(after, context);
  };
  const walk = (node: HastNode, context = "") => {
    if (!node.children || linked.size === eligible.length) return;
    const next: HastNode[] = [];
    let changed = false;
    let before = context;
    for (const child of node.children) {
      if (child.type === "text" && child.value) {
        const pieces = splitText(child.value, before);
        before = keep(before + child.value);
        if (pieces) {
          next.push(...pieces);
          changed = true;
          continue;
        }
      } else {
        // HTML that MDX keeps as JSX counts the same as the element it names.
        const name = child.type === "element" ? child.tagName : child.type === "mdxJsxTextElement" ? child.name : undefined;
        const inline = INLINE_TAGS.has(name ?? "");
        if (!skipped(child)) walk(child, inline ? before : "");
        before = inline ? after(before, child) : "";
      }
      next.push(child);
    }
    if (changed) node.children = next;
  };
  walk(tree);
  return order;
}

/** The rehype plugin: definitions on authors' glossary links everywhere but the glossary itself,
 * and first-mention links on teaching pages. */
export function rehypeGlossaryTerms() {
  // Named, so the configured plugin order can be checked (test/astro-config.test.ts).
  return function glossaryTerms() {
    return (tree: HastNode, file: { path?: string; history?: string[] }) => {
      const id = contentId(file.path ?? file.history?.[0]);
      if (id === undefined || id === "glossary") return;
      const terms = loadGlossaryTerms();
      const covered = decorateGlossaryLinks(tree, terms);
      if (SCOPE.test(id)) linkGlossaryTerms(tree, id, terms, covered);
    };
  };
}
