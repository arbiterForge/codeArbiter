import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { glossarySlug, glossaryTerms, loadGlossaryTerms, parseGlossary, plainInline, TERM_FORMS, type GlossaryTerm } from "./glossary-terms";
import { contentId, decorateGlossaryLinks, linkGlossaryTerms } from "./rehype-glossary-terms";

const glossary = readFileSync(new URL("../../src/content/docs/glossary.md", import.meta.url), "utf8");

interface Node {
  type: string;
  tagName?: string;
  name?: string;
  value?: string;
  properties?: Record<string, unknown>;
  attributes?: { type: string; name: string; value: string }[];
  children?: Node[];
}
const text = (value: string): Node => ({ type: "text", value });
const el = (tagName: string, properties: Record<string, unknown>, ...children: (Node | string)[]): Node => ({
  type: "element",
  tagName,
  properties,
  children: children.map((child) => (typeof child === "string" ? text(child) : child)),
});
const root = (...children: Node[]): Node => ({ type: "root", children });
/** HTML written in an MDX page, which MDX keeps as JSX rather than as an element. */
const jsx = (name: string, attributes: Record<string, string>, ...children: (Node | string)[]): Node => ({
  type: "mdxJsxFlowElement",
  name,
  attributes: Object.entries(attributes).map(([key, value]) => ({ type: "mdxJsxAttribute", name: key, value })),
  children: children.map((child) => (typeof child === "string" ? text(child) : child)),
});
const termLinks = (node: Node): Node[] => [
  ...(node.type === "element" && node.tagName === "a" && (node.properties?.className as string[] | undefined)?.includes("ca-term") ? [node] : []),
  ...(node.children ?? []).flatMap(termLinks),
];
const textOf = (node: Node): string => node.value ?? (node.children ?? []).map(textOf).join("");

const term = (slug: string, forms: string[], extra: Partial<GlossaryTerm> = {}): GlossaryTerm => ({ slug, term: slug, definition: `The ${slug}.`, forms, ...extra });

describe("the glossary as data", () => {
  const entries = parseGlossary(glossary);
  const headings = [...glossary.matchAll(/^## (.+)$/gm)].map((match) => match[1].trim());

  it("reads every entry of the glossary page, in order", () => {
    expect(entries.map((entry) => entry.term)).toEqual(headings);
    expect(entries.length).toBeGreaterThan(25);
  });

  it("keeps a definition's words and code, and drops its closing pointer into the home page", () => {
    const adr = entries.find((entry) => entry.slug === "adr")!;
    expect(adr.definition).toMatch(/^An Architecture Decision Record: a numbered, dated, user-attributed file under `\.codearbiter\/decisions\/`/);
    expect(adr.definition).not.toMatch(/See /);
    expect(adr.home).toBe("/concepts/adrs/");
    for (const entry of entries) {
      expect(entry.definition, entry.term).not.toMatch(/\]\(|\*\*/);
      expect(entry.definition.length, entry.term).toBeGreaterThan(30);
    }
  });

  it("decides, entry by entry, which words name a term, and has no decision for an entry that is gone", () => {
    expect(() => glossaryTerms(glossary)).not.toThrow();
    expect(Object.keys(TERM_FORMS).sort()).toEqual(entries.map((entry) => entry.slug).sort());
    expect(() => glossaryTerms(`${glossary}\n## Brand New Term\n\nA definition nobody has decided on yet.\n`)).toThrow(/brand-new-term/);
  });

  it("never lets two terms claim the same spelling", () => {
    const owners = new Map<string, string>();
    for (const entry of loadGlossaryTerms()) {
      for (const form of entry.forms) {
        const key = form.toLowerCase();
        expect(owners.get(key), `${form} is claimed by ${owners.get(key)} and ${entry.slug}`).toBeUndefined();
        owners.set(key, entry.slug);
      }
    }
  });

  it("makes anchors the way the page's headings get them, and reads inline markdown as text", () => {
    expect(glossarySlug("Arbiter (enabled flag)")).toBe("arbiter-enabled-flag");
    expect(glossarySlug("CONFIRM-NN")).toBe("confirm-nn");
    expect(plainInline("Run [the `adr` command](/x/) on **this** *one*; `keep_*this*`")).toBe("Run the `adr` command on this one; `keep_*this*`");
    expect(plainInline("See [`a]b` here](/x/).")).toBe("See `a]b` here.");
  });

  it("reads link text in linear time, even when it never closes", () => {
    const hostile = `[${"``".repeat(5000)}`;
    const started = performance.now();
    expect(plainInline(hostile)).toBe(hostile);
    expect(performance.now() - started).toBeLessThan(250);
  });

  it("maps content files to the ids pages are known by", () => {
    expect(contentId("/repo/site/src/content/docs/guides/index.mdx")).toBe("guides");
    expect(contentId("C:\\repo\\site\\src\\content\\docs\\concepts\\adrs.mdx")).toBe("concepts/adrs");
    expect(contentId("/repo/site/src/content/docs/concepts.mdx")).toBe("concepts");
    expect(contentId("/repo/site/src/pages/x.astro")).toBeUndefined();
  });
});

describe("the shipped spellings", () => {
  const shipped = loadGlossaryTerms();
  const linked = (sentence: string, page = "guides/example") => {
    const tree = root(el("p", {}, sentence));
    return linkGlossaryTerms(tree, page, shipped);
  };

  it("link a term only in the sense the glossary gives it", () => {
    expect(linked("Initialized means the body marker is present.")).toEqual([]);
    expect(linked("It writes a digest-bound gate-pass marker for the staged lines.")).toEqual(["marker"]);
    expect(linked("Codex reviews the hook set through /hooks.")).toEqual(["hook"]);
    expect(linked("The pre-commit hook runs in git.")).toEqual([]);
    expect(linked("A known CRITICAL advisory blocks the install.")).toEqual([]);
    expect(linked("That check is advisory and never blocks.")).toEqual([]);
    expect(linked("The Pre-commit hook runs in git.")).toEqual([]);
    expect(linked("Any declared provenance closeout must pass.")).toEqual([]);
    expect(linked("Set a PATH override to change it.")).toEqual([]);
    expect(linked("Public skills use the $ca-<name> form.")).toEqual([]);
    expect(linked("An agent writes code.")).toEqual([]);
  });
});

describe("linking first mentions", () => {
  const terms = [
    term("lane", ["lane", "lanes"]),
    term("adr", ["ADR", "ADRs"], { home: "/concepts/adrs/" }),
    term("hook", ["hook", "hooks"], { notAfter: /\bgit\s+$/ }),
    term("blocking-gate", ["blocking gate"]),
    term("gate", []),
  ];

  it("links only the first mention of each term, longest spelling first", () => {
    const tree = root(el("p", {}, "A lane routes work. Another lane follows. A blocking gate stops it."));
    expect(linkGlossaryTerms(tree, "guides/x", terms)).toEqual(["lane", "blocking-gate"]);
    const links = termLinks(tree);
    expect(links.map(textOf)).toEqual(["lane", "blocking gate"]);
    expect(links[0].properties).toMatchObject({ href: "/glossary/#lane", dataTerm: "lane", dataTermDef: "The lane." });
    expect(textOf(tree)).toBe("A lane routes work. Another lane follows. A blocking gate stops it.");
  });

  it("leaves headings, links, code, tables and opted-out content alone", () => {
    const tree = root(
      el("h2", {}, "The lane"),
      el("p", {}, el("a", { href: "/x/" }, "lane"), " and ", el("code", {}, "lane")),
      el("table", {}, el("tr", {}, el("td", {}, "lane"))),
      el("div", { className: ["not-content"] }, el("p", {}, "lane")),
      el("p", { dataNoTerms: "" }, "lane"),
      el("p", {}, "Finally, a lane."),
    );
    linkGlossaryTerms(tree, "guides/x", terms);
    const links = termLinks(tree);
    expect(links).toHaveLength(1);
    expect(textOf(tree.children!.at(-1)!)).toBe("Finally, a lane.");
    expect(termLinks(tree.children!.at(-1)!)).toHaveLength(1);
  });

  it("applies the same rules to HTML that an MDX page keeps as JSX, and reads a component's prose", () => {
    const [link, evidence, details, aside] = [
      jsx("a", { href: "/x/" }, "lane"),
      jsx("div", { class: "ca-evidence" }, el("p", {}, "lane")),
      jsx("details", {}, jsx("summary", {}, "Why every lane"), el("p", {}, "Inside, a lane.")),
      jsx("Aside", {}, el("p", {}, "An ADR applies.")),
    ];
    const tree = root(link, evidence, details, aside);
    linkGlossaryTerms(tree, "guides/x", terms);
    expect(termLinks(tree).map(textOf)).toEqual(["lane", "ADR"]);
    for (const untouched of [link, evidence, details.children![0]]) expect(termLinks(untouched)).toHaveLength(0);
    expect(termLinks(details.children![1])).toHaveLength(1);
    expect(termLinks(aside)).toHaveLength(1);
    expect(textOf(tree)).toBe("lanelaneWhy every laneInside, a lane.An ADR applies.");
  });

  it("reads the words before a mention across inline elements, such as a code span", () => {
    const paragraph = el("p", {}, el("code", {}, "git"), " hook runs first, then any hook.");
    linkGlossaryTerms(root(paragraph), "guides/x", terms);
    // The first "hook" follows `git`, so only the second one links.
    expect(paragraph.children!.map(textOf)).toEqual(["git", " hook runs first, then any ", "hook", "."]);
    expect(termLinks(paragraph)).toEqual([paragraph.children![2]]);

    // The same holds when the mention sits inside emphasis, but not across separate blocks.
    const emphasis = el("p", {}, el("code", {}, "git"), " ", el("em", {}, "hooks"), " run first, then any hook.");
    linkGlossaryTerms(root(emphasis), "guides/x", terms);
    expect(termLinks(emphasis).map(textOf)).toEqual(["hook"]);
    expect(termLinks(emphasis.children![2])).toHaveLength(0);
    // An inline code span that MDX keeps as JSX carries its words too.
    const jsxCode: Node = { type: "mdxJsxTextElement", name: "code", attributes: [], children: [text("git")] };
    const mdx = el("p", {}, jsxCode, " hooks run first, then any hook.");
    linkGlossaryTerms(root(mdx), "guides/x", terms);
    expect(termLinks(mdx).map(textOf)).toEqual(["hook"]);
    const blocks = root(el("p", {}, "Set up git"), el("p", {}, "Hooks run first."));
    linkGlossaryTerms(blocks, "guides/x", terms);
    expect(termLinks(blocks).map(textOf)).toEqual(["Hooks"]);
  });

  it("does not carry the words before an MDX expression past it, which renders words unread", () => {
    // The span renders "integration uses a", so the mention follows those words, not `git`.
    const expression: Node = { type: "mdxTextExpression", value: "'integration uses a'" } as Node;
    const span: Node = { type: "mdxJsxTextElement", name: "span", attributes: [], children: [expression] };
    const paragraph = el("p", {}, "git ", span, " hook runs.");
    linkGlossaryTerms(root(paragraph), "guides/x", terms);
    expect(termLinks(paragraph).map(textOf)).toEqual(["hook"]);
    // Words after the expression still count: `git` there rules the mention out.
    const later = el("p", {}, "git ", { type: "mdxJsxTextElement", name: "span", attributes: [],
      children: [{ type: "mdxTextExpression", value: "x" } as Node, text(" or git")] } as Node, " hook runs.");
    linkGlossaryTerms(root(later), "guides/x", terms);
    expect(termLinks(later)).toHaveLength(0);
  });

  it("matches a capitalised spelling only as written, and skips a mention the words before it rule out", () => {
    const tree = root(el("p", {}, "adrs are not ADRs. The git hooks differ from a hook."));
    linkGlossaryTerms(tree, "guides/x", terms);
    expect(termLinks(tree).map(textOf)).toEqual(["ADRs", "hook"]);
    expect(textOf(tree)).toBe("adrs are not ADRs. The git hooks differ from a hook.");
  });

  it("does not link a term on the page that explains it, nor a spelling inside a command or path", () => {
    const tree = root(el("p", {}, "An ADR records a choice. Run /ca:lane or lane.md here."));
    expect(linkGlossaryTerms(tree, "concepts/adrs", terms)).toEqual([]);
  });

  it("gives an author's own glossary links the definition, and does not link those terms again", () => {
    const tree = root(el("p", {}, el("a", { href: "/glossary/#gate" }, "Gates"), " guard each lane. Every lane has gates."));
    const covered = decorateGlossaryLinks(tree, terms);
    expect([...covered]).toEqual(["gate"]);
    linkGlossaryTerms(tree, "guides/x", terms, covered);
    const links = termLinks(tree);
    expect(links.map(textOf)).toEqual(["Gates", "lane"]);
    expect(links[0].properties).toMatchObject({ href: "/glossary/#gate", dataTerm: "gate", dataTermDef: "The gate." });
  });
});
